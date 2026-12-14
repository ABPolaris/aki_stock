"""插件运行时容器：把配置、数据源、名称解析、自选股存储装在一起。

命令层只依赖这个容器，不直接 import AKShare，也不关心配置文件位置；
测试可以注入假 resolver / 假 quotes / 临时目录，完整走一遍命令逻辑。
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .config import Config
from .quote import BACKGROUND_GRACE_SECONDS, COMMAND_BUDGET_SECONDS
from .resolver import StockResolver
from .sources import AkshareGate, QuoteService
from .storage import WatchlistStore


def coerce_config(value: Any) -> Config:
    if isinstance(value, Config):
        return value
    if hasattr(value, "model_dump"):
        value = value.model_dump()
    return Config.model_validate(value or {})


@dataclass(frozen=True, slots=True)
class PluginHotReloadRule:
    """与宿主 ``HotReloadRule`` 同形的轻量声明，避免第三方插件依赖 app 内部模块。"""

    path: str
    hot_reload: bool
    reason: str = ""


class AkiStockConfigConsumer:
    """让“数据源”和“自选股上限”保存后原地生效，不必重载整个插件。"""

    def __init__(self, runtime: AkiStockRuntime, plugin_name: str) -> None:
        self._runtime = runtime
        self.name = plugin_name
        self.config_paths = (f"plugin.{plugin_name}",)

    @property
    def hot_reload_policies(self) -> tuple[PluginHotReloadRule, ...]:
        prefix = f"plugin.{self.name}"
        return (
            PluginHotReloadRule(
                f"{prefix}.source",
                True,
                "数据源在每次查询时读取，保存后下一条命令即生效",
            ),
            PluginHotReloadRule(
                f"{prefix}.watchlist_limit",
                True,
                "自选股上限在增删时读取，保存后立即生效",
            ),
        )

    async def apply_config(self, config: Any) -> None:
        self._runtime.update_config(coerce_config(config))


class AkiStockRuntime:
    def __init__(
        self,
        config: Config,
        data_dir: Path,
        *,
        logger: Any | None = None,
        gate: AkshareGate | None = None,
        resolver: StockResolver | None = None,
        quotes: QuoteService | None = None,
        watchlists: WatchlistStore | None = None,
        sleep: Any | None = None,
        command_budget: float = COMMAND_BUDGET_SECONDS,
        background_grace: float = BACKGROUND_GRACE_SECONDS,
    ) -> None:
        self.config = config
        self.data_dir = Path(data_dir)
        self.logger = logger
        self.gate = gate or AkshareGate()
        self.resolver = resolver or StockResolver(self.gate, logger=logger)
        self.quotes = quotes or QuoteService(config.source, self.gate, logger=logger)
        self.watchlists = watchlists or WatchlistStore(
            self.data_dir / "watchlists.json", logger=logger
        )
        self.sleep = sleep or asyncio.sleep
        self.command_budget = float(command_budget)
        self.background_grace = float(background_grace)
        self._ctx: Any | None = None
        self._consumer: AkiStockConfigConsumer | None = None
        self._tasks: set[asyncio.Task] = set()

    @classmethod
    def from_context(cls, ctx: Any) -> AkiStockRuntime:
        runtime = cls(
            coerce_config(getattr(ctx, "config", None)),
            Path(getattr(ctx, "data_dir", Path.cwd())),
            logger=getattr(ctx, "logger", None),
        )
        runtime._ctx = ctx
        return runtime

    @property
    def plugin_name(self) -> str:
        return "aki_stock"

    def update_config(self, config: Config) -> None:
        self.config = config
        set_source = getattr(self.quotes, "set_source", None)
        if callable(set_source):
            set_source(config.source)

    def register_config_consumer(self) -> None:
        ctx = self._ctx
        control = getattr(ctx, "plugin_control", None)
        register = getattr(control, "register_config_consumer", None)
        if not callable(register):
            return
        plugin_name = str(getattr(ctx, "plugin_name", self.plugin_name) or self.plugin_name)
        consumer = AkiStockConfigConsumer(self, plugin_name)
        try:
            register(plugin_name, consumer)
        except Exception as exc:  # pragma: no cover - 宿主未提供时不影响主流程
            self.log_warning(f"注册配置热重载失败: {type(exc).__name__}: {exc}")
            return
        self._consumer = consumer

    async def close(self) -> None:
        tasks = list(self._tasks)
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        self._tasks.clear()
        if self._consumer is None:
            return
        ctx = self._ctx
        control = getattr(ctx, "plugin_control", None)
        unregister = getattr(control, "unregister_config_consumer", None)
        plugin_name = str(getattr(ctx, "plugin_name", self.plugin_name) or self.plugin_name)
        if callable(unregister):
            try:
                unregister(plugin_name)
            except Exception as exc:  # pragma: no cover - 卸载阶段只记日志
                self.log_warning(f"注销配置热重载失败: {type(exc).__name__}: {exc}")
        self._consumer = None

    def create_task(self, coroutine: Any) -> asyncio.Task:
        """登记后台查询；宿主可用时走 PluginMessaging 的托管任务。"""

        ctx = self._ctx
        creator = getattr(ctx, "create_task", None)
        try:
            if callable(creator):
                task = creator(coroutine)
            else:
                task = asyncio.create_task(coroutine)
        except Exception:
            close = getattr(coroutine, "close", None)
            if callable(close):
                close()
            raise
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    async def wait_background(self) -> None:
        """等待当前后台任务结束，供测试和关闭阶段使用。"""

        while self._tasks:
            await asyncio.gather(*list(self._tasks), return_exceptions=True)

    async def send_control(self, kind: str, conv_id: str | int, text: str) -> bool:
        """发送不进入模型上下文的控制消息（例如慢查询的 ack）。

        走插件自己的 ``ctx.send_group`` / ``ctx.send_private`` 并显式
        ``record=False``，避免宿主把“正在查询…”记成一条命令结果。
        旧宿主不支持 ``record`` 时退回普通发送；是否成功用返回值告知调用方。
        """

        ctx = self._ctx
        sender_name = "send_group" if kind == "group" else "send_private"
        sender = getattr(ctx, sender_name, None)
        if not callable(sender):
            return False
        try:
            await sender(str(conv_id), text, record=False)
            return True
        except TypeError:
            # 兼容参数尚未包含 record 的宿主；旧宿主没有发送历史，不会污染上下文。
            try:
                await sender(str(conv_id), text)
                return True
            except Exception as exc:  # pragma: no cover - 发送失败只记日志
                self.log_warning(f"控制消息发送失败: {type(exc).__name__}: {exc}")
                return False
        except Exception as exc:  # pragma: no cover - 发送失败只记日志
            self.log_warning(f"控制消息发送失败: {type(exc).__name__}: {exc}")
            return False

    def log_warning(self, message: str) -> None:
        if self.logger is None:
            return
        try:
            self.logger.warning(message[:500])
        except Exception:  # pragma: no cover - 日志失败不影响业务
            pass

    def log_error(self, message: str) -> None:
        if self.logger is None:
            return
        try:
            self.logger.error(message[:500])
        except Exception:  # pragma: no cover - 日志失败不影响业务
            pass


__all__ = [
    "AkiStockConfigConsumer",
    "AkiStockRuntime",
    "PluginHotReloadRule",
    "coerce_config",
]
