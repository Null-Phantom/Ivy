"""SQLite-backed LangGraph checkpointer and resumable AgentTaskRecord checkpoint store."""

from __future__ import annotations

import base64
import json
from collections.abc import AsyncIterator, Iterator, Sequence
from datetime import UTC, datetime
from typing import Any

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import (
    BaseCheckpointSaver,
    ChannelVersions,
    Checkpoint,
    CheckpointMetadata,
    CheckpointTuple,
    get_checkpoint_id,
)

from ivy.agent.models import AgentTaskRecord
from ivy.persistence.sqlite import CheckpointRecord, CheckpointWriteRecord, SqliteDatabase

_AGENT_SNAPSHOT_NS = "__ivy_agent_snapshot__"


class SqliteLangGraphCheckpointer(BaseCheckpointSaver[str]):
    """Async SQLite checkpoint saver integrating LangGraph state with Ivy's SQLite DB."""

    def __init__(self, db: SqliteDatabase) -> None:
        super().__init__()
        self._db = db

    async def save_agent_snapshot(self, record: AgentTaskRecord, *, step_index: int) -> str:
        """Persist an inspectable, resumable AgentTaskRecord checkpoint."""
        ts_ms = int(datetime.now(UTC).timestamp() * 1000)
        checkpoint_id = f"chk_{record.task_id}_{step_index}_{ts_ms}"
        updated = record.model_copy(
            update={"checkpoint": checkpoint_id, "updated_at": datetime.now(UTC)}
        )
        await self._db.save_checkpoint(
            CheckpointRecord(
                checkpoint_id=checkpoint_id,
                task_id=record.task_id,
                thread_id=record.task_id,
                checkpoint_ns=_AGENT_SNAPSHOT_NS,
                parent_checkpoint_id=record.checkpoint,
                step_index=step_index,
                lifecycle_state=str(record.lifecycle_state),
                state_json=updated.model_dump_json(),
                metadata_json=json.dumps(
                    {
                        "execution_mode": record.execution_mode,
                        "approval_status": record.approval_status,
                        "completed_steps": len(record.completed_steps),
                    }
                ),
                created_at=datetime.now(UTC).isoformat(),
            )
        )
        return checkpoint_id

    async def load_latest_agent_snapshot(self, task_id: str) -> AgentTaskRecord | None:
        rec = await self._db.get_checkpoint(
            thread_id=task_id,
            checkpoint_ns=_AGENT_SNAPSHOT_NS,
        )
        if rec is None:
            return None
        return AgentTaskRecord.model_validate_json(rec.state_json)

    async def list_task_checkpoints(self, task_id: str) -> list[CheckpointRecord]:
        return await self._db.list_checkpoints(task_id=task_id, limit=50)

    def _encode_typed(self, value: Any) -> tuple[str, str]:
        type_tag, raw_bytes = self.serde.dumps_typed(value)
        return type_tag, base64.b64encode(raw_bytes).decode("ascii")

    def _decode_typed(self, type_tag: str, encoded: str) -> Any:
        raw_bytes = base64.b64decode(encoded.encode("ascii"))
        return self.serde.loads_typed((type_tag, raw_bytes))

    async def aget_tuple(self, config: RunnableConfig) -> CheckpointTuple | None:
        configurable = config.get("configurable", {})
        thread_id = str(configurable.get("thread_id", ""))
        checkpoint_ns = str(configurable.get("checkpoint_ns", ""))
        checkpoint_id = get_checkpoint_id(config)
        if not thread_id:
            return None

        record = await self._db.get_checkpoint(
            thread_id=thread_id,
            checkpoint_ns=checkpoint_ns,
            checkpoint_id=checkpoint_id,
        )
        if record is None:
            return None

        envelope = json.loads(record.state_json)
        checkpoint: Checkpoint = self._decode_typed(
            str(envelope["checkpoint_type"]),
            str(envelope["checkpoint_b64"]),
        )
        meta_env = json.loads(record.metadata_json)
        metadata: CheckpointMetadata = self._decode_typed(
            str(meta_env["metadata_type"]),
            str(meta_env["metadata_b64"]),
        )
        writes = await self._db.list_checkpoint_writes(
            thread_id=thread_id,
            checkpoint_ns=checkpoint_ns,
            checkpoint_id=record.checkpoint_id,
        )
        pending_writes = [
            (
                w.write_task_id,
                w.channel,
                self._decode_typed(w.value_type, w.value_json),
            )
            for w in writes
        ]
        parent_cfg: RunnableConfig | None = (
            {
                "configurable": {
                    "thread_id": thread_id,
                    "checkpoint_ns": checkpoint_ns,
                    "checkpoint_id": record.parent_checkpoint_id,
                }
            }
            if record.parent_checkpoint_id
            else None
        )
        return CheckpointTuple(
            config={
                "configurable": {
                    "thread_id": thread_id,
                    "checkpoint_ns": checkpoint_ns,
                    "checkpoint_id": record.checkpoint_id,
                }
            },
            checkpoint=checkpoint,
            metadata=metadata,
            parent_config=parent_cfg,
            pending_writes=pending_writes,
        )

    async def aput(
        self,
        config: RunnableConfig,
        checkpoint: Checkpoint,
        metadata: CheckpointMetadata,
        new_versions: ChannelVersions,
    ) -> RunnableConfig:
        _ = new_versions
        configurable = config.get("configurable", {})
        thread_id = str(configurable.get("thread_id", ""))
        checkpoint_ns = str(configurable.get("checkpoint_ns", ""))
        parent_checkpoint_id = get_checkpoint_id(config)
        checkpoint_id = str(checkpoint["id"])

        c_type, c_b64 = self._encode_typed(checkpoint)
        m_type, m_b64 = self._encode_typed(metadata)
        step_val = int(metadata.get("step", 0)) if isinstance(metadata, dict) else 0

        await self._db.save_checkpoint(
            CheckpointRecord(
                checkpoint_id=checkpoint_id,
                task_id=thread_id,
                thread_id=thread_id,
                checkpoint_ns=checkpoint_ns,
                parent_checkpoint_id=parent_checkpoint_id,
                step_index=step_val,
                lifecycle_state="langgraph_checkpoint",
                state_json=json.dumps({"checkpoint_type": c_type, "checkpoint_b64": c_b64}),
                metadata_json=json.dumps({"metadata_type": m_type, "metadata_b64": m_b64}),
                created_at=datetime.now(UTC).isoformat(),
            )
        )
        return {
            "configurable": {
                "thread_id": thread_id,
                "checkpoint_ns": checkpoint_ns,
                "checkpoint_id": checkpoint_id,
            }
        }

    async def aput_writes(
        self,
        config: RunnableConfig,
        writes: Sequence[tuple[str, Any]],
        task_id: str,
        task_path: str = "",
    ) -> None:
        _ = task_path
        configurable = config.get("configurable", {})
        thread_id = str(configurable.get("thread_id", ""))
        checkpoint_ns = str(configurable.get("checkpoint_ns", ""))
        checkpoint_id = str(configurable.get("checkpoint_id", ""))
        if not thread_id or not checkpoint_id:
            return

        records: list[CheckpointWriteRecord] = []
        for idx, (channel, value) in enumerate(writes):
            v_type, v_b64 = self._encode_typed(value)
            records.append(
                CheckpointWriteRecord(
                    thread_id=thread_id,
                    checkpoint_ns=checkpoint_ns,
                    checkpoint_id=checkpoint_id,
                    write_task_id=task_id,
                    idx=idx,
                    channel=str(channel),
                    value_type=v_type,
                    value_json=v_b64,
                )
            )
        await self._db.save_checkpoint_writes(records)

    async def alist(
        self,
        config: RunnableConfig | None,
        *,
        filter: dict[str, Any] | None = None,
        before: RunnableConfig | None = None,
        limit: int | None = None,
    ) -> AsyncIterator[CheckpointTuple]:
        _ = (filter, before)
        configurable = config.get("configurable", {}) if config else {}
        thread_id = str(configurable.get("thread_id", "")) or None
        checkpoint_ns = (
            str(configurable["checkpoint_ns"])
            if configurable and "checkpoint_ns" in configurable
            else ""
        )
        rows = await self._db.list_checkpoints(
            thread_id=thread_id,
            checkpoint_ns=checkpoint_ns,
            limit=limit or 20,
        )
        for rec in rows:
            tup = await self.aget_tuple(
                {
                    "configurable": {
                        "thread_id": rec.thread_id,
                        "checkpoint_ns": rec.checkpoint_ns,
                        "checkpoint_id": rec.checkpoint_id,
                    }
                }
            )
            if tup is not None:
                yield tup

    def get_tuple(self, config: RunnableConfig) -> CheckpointTuple | None:
        raise NotImplementedError("Use async LangGraph methods (aget_tuple / ainvoke).")

    def list(
        self,
        config: RunnableConfig | None,
        *,
        filter: dict[str, Any] | None = None,
        before: RunnableConfig | None = None,
        limit: int | None = None,
    ) -> Iterator[CheckpointTuple]:
        raise NotImplementedError("Use async LangGraph methods (alist / ainvoke).")

    def put(
        self,
        config: RunnableConfig,
        checkpoint: Checkpoint,
        metadata: CheckpointMetadata,
        new_versions: ChannelVersions,
    ) -> RunnableConfig:
        raise NotImplementedError("Use async LangGraph methods (aput / ainvoke).")

    def put_writes(
        self,
        config: RunnableConfig,
        writes: Sequence[tuple[str, Any]],
        task_id: str,
        task_path: str = "",
    ) -> None:
        raise NotImplementedError("Use async LangGraph methods (aput_writes / ainvoke).")
