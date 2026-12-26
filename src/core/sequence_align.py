"""
NIKKI++ 品质排序序列对齐模块 (core/sequence_align.py)

依据 691 页 captures（9,373 卡）已验证规律：
- 品质排序完整键为：星级降序、同星级基础件 ID 升序，即 (-rarity, int(base_id))；
- 同基础件的原色 / 焕新 / 进化形态共享相同排序键，相邻排布且不推进锚点；
- 开录前仅在明确确认为「品质」排序时启用；确认不了或选择获取时间/等级时整体关闭，绝不猜测；
- 每分区开头不加约束（避开新件置顶段），录到连续 16 张符合排序规矩的识别卡后才激活；
  若整区凑不齐连续 16 张合规，整区不启用并记日志；
- 软约束而非硬黑名单：顺序冲突时对落后于锚点的候选施加校准罚分并重排；
  冲突 + 低分差 → 进未匹配（候选按顺序约束重排）；
  冲突 + 高分差 → 不拒绝、不推进锚点、记冲突日志；
- 仅用高置信卡或手动 assign 确认过的件推进锚点；全部本地计算，不上传任何用户序列。
"""
from __future__ import annotations

import logging
from typing import Any, Callable

logger = logging.getLogger(__name__)

# 默认参数（由 tools/eval_matcher.py & 回放实验拟合标定，支持参数显式覆盖）
DEFAULT_WARMUP_RUN_LEN = 16
DEFAULT_PENALTY_SAME_RARITY = 0.12
DEFAULT_PENALTY_HIGHER_RARITY = 0.18
DEFAULT_HIGH_CONF_SCORE = 0.80
DEFAULT_HIGH_CONF_GAP = 0.05
DEFAULT_CONFLICT_HIGH_GAP = 0.085
DEFAULT_CONFLICT_HIGH_SCORE = 0.72


def make_cloth_sort_key(
    iid: str,
    icon_index: dict[str, dict[str, Any]],
    clothes_by_id: dict[str, dict[str, Any]],
) -> tuple[tuple[int, int], str] | None:
    """返回服装形态的品质排序键 ((-rarity, int_base_id), base_id_str)。"""
    info = icon_index.get(str(iid))
    if not info:
        return None
    bid = str(info.get("base_id") or iid).strip()
    base_cloth = clothes_by_id.get(bid)
    if not base_cloth:
        return None
    try:
        rarity = int(base_cloth.get("version") or base_cloth.get("rarity") or 0)
        bid_int = int(bid) if bid.isdigit() else 0
    except (TypeError, ValueError):
        return None
    if bid_int <= 0:
        return None
    return (-rarity, bid_int), bid


def make_makeup_sort_key(
    mid: str,
    by_id: dict[str, dict[str, Any]],
) -> tuple[tuple[int, int], str] | None:
    """返回妆容的品质排序键 ((-rarity, int_root_id), root_id_str)。"""
    info = by_id.get(str(mid))
    if not info:
        return None
    rid = str(info.get("root_id") or info.get("id") or mid).strip()
    try:
        rarity = int(info.get("rarity") or 0)
        rid_int = int(rid) if rid.isdigit() else 0
    except (TypeError, ValueError):
        return None
    if rid_int <= 0:
        return None
    return (-rarity, rid_int), rid


class QualitySequenceAligner:
    """单分区品质排序软约束对齐器（服装与妆容共用，纯本地运行）。"""

    def __init__(
        self,
        section: str,
        *,
        enabled: bool,
        sort_key_fn: Callable[[str], tuple[tuple[int, int], str] | None],
        assigned_base_ids: set[str] | frozenset[str] = frozenset(),
        warmup_run_len: int = DEFAULT_WARMUP_RUN_LEN,
        penalty_same_rarity: float = DEFAULT_PENALTY_SAME_RARITY,
        penalty_higher_rarity: float = DEFAULT_PENALTY_HIGHER_RARITY,
        high_conf_score: float = DEFAULT_HIGH_CONF_SCORE,
        high_conf_gap: float = DEFAULT_HIGH_CONF_GAP,
        conflict_high_gap: float = DEFAULT_CONFLICT_HIGH_GAP,
        conflict_high_score: float = DEFAULT_CONFLICT_HIGH_SCORE,
    ) -> None:
        self.section = str(section or "")
        self.enabled = bool(enabled)
        self.sort_key_fn = sort_key_fn
        self.assigned_base_ids = frozenset(str(x) for x in assigned_base_ids)
        self.warmup_run_len = max(1, int(warmup_run_len))
        self.penalty_same_rarity = float(penalty_same_rarity)
        self.penalty_higher_rarity = float(penalty_higher_rarity)
        self.high_conf_score = float(high_conf_score)
        self.high_conf_gap = float(high_conf_gap)
        self.conflict_high_gap = float(conflict_high_gap)
        self.conflict_high_score = float(conflict_high_score)

        # 预热与锚点状态
        self.active: bool = False
        self._warmup_streak: int = 0
        self._max_streak: int = 0
        self._accepted_seen: int = 0
        self._warmup_prev_key: tuple[int, int] | None = None
        self._warmup_prev_base: str = ""
        self._warmup_anchor_key: tuple[int, int] | None = None
        self._warmup_anchor_base: str = ""

        self.anchor_key: tuple[int, int] | None = None
        self.anchor_base_id: str = ""
        self.conflict_logs: list[dict[str, Any]] = []
        self.stats: dict[str, int] = {
            "activated": 0,
            "conflicts_total": 0,
            "conflicts_to_unmatched": 0,
            "conflicts_accepted_no_advance": 0,
            "anchor_advances": 0,
        }

    def is_conflict(self, cand_iid: str) -> bool:
        if not self.enabled or not self.active or self.anchor_key is None:
            return False
        res = self.sort_key_fn(str(cand_iid))
        if res is None:
            return False
        ckey, cbase = res
        if cbase == self.anchor_base_id:
            return False
        return ckey <= self.anchor_key

    def compute_penalty(self, cand_iid: str) -> float:
        if not self.enabled or not self.active or self.anchor_key is None:
            return 0.0
        res = self.sort_key_fn(str(cand_iid))
        if res is None:
            return 0.0
        ckey, cbase = res
        if cbase == self.anchor_base_id:
            return 0.0
        if ckey > self.anchor_key:
            return 0.0
        # 跨星级逆序（例如锚点已在 4 星却回跳 5 星）罚分更重
        if ckey[0] < self.anchor_key[0]:
            return self.penalty_higher_rarity
        return self.penalty_same_rarity

    def rerank_candidates(self, candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """按软顺序约束（visual_score - penalty）重排候选列表（不删除候选，不做硬黑名单）。"""
        if not self.enabled or not self.active or self.anchor_key is None or not candidates:
            return list(candidates or [])
        scored: list[tuple[float, float, int, dict[str, Any]]] = []
        for idx, c in enumerate(candidates):
            if not isinstance(c, dict) or not c.get("id"):
                continue
            cid = str(c["id"])
            vis = float(c.get("score") or 0.0)
            pen = self.compute_penalty(cid)
            adj = vis - pen
            scored.append((adj, vis, -idx, dict(c)))
        scored.sort(key=lambda x: (x[0], x[1], x[2]), reverse=True)
        return [x[3] for x in scored]

    def evaluate_match(
        self,
        best_iid: str,
        best_score: float,
        other_best: float,
        candidates: list[dict[str, Any]],
        *,
        is_manual_assigned: bool = False,
        page: str = "",
    ) -> dict[str, Any]:
        """
        在基础三道闸视觉识别之后执行顺序约束判定：
        - 未启用或仍在 16 张预热期：不约束，原样返回；
        - 激活后若视觉 Top1 与当前锚点冲突：
            * 冲突 + 高分差（或手动 assign 最高置信件）→ 不拒绝、不推进锚点、记冲突日志；
            * 冲突 + 低分差 → 拒收进未匹配（reason='order_conflict'），候选按顺序约束重排，记冲突日志；
        - 未冲突 → 通过（由调用方后续调 observe_accepted 按高置信度决定是否推进锚点）。
        """
        gap = float(best_score) - float(other_best)
        if not self.enabled:
            return {
                "conflict": False,
                "reject": False,
                "advance_allowed": False,
                "penalty": 0.0,
                "decision": "disabled",
                "candidates": list(candidates or []),
                "log_entry": None,
            }
        if not self.active or self.anchor_key is None:
            return {
                "conflict": False,
                "reject": False,
                "advance_allowed": True,
                "penalty": 0.0,
                "decision": "warmup",
                "candidates": list(candidates or []),
                "log_entry": None,
            }

        pen = self.compute_penalty(best_iid)
        if pen <= 0.0:
            return {
                "conflict": False,
                "reject": False,
                "advance_allowed": True,
                "penalty": 0.0,
                "decision": "pass",
                "candidates": list(candidates or []),
                "log_entry": None,
            }

        self.stats["conflicts_total"] += 1
        res_k = self.sort_key_fn(str(best_iid))
        cand_base = res_k[1] if res_k else str(best_iid)
        is_assigned_hit = bool(is_manual_assigned or cand_base in self.assigned_base_ids)
        high_gap_conflict = is_assigned_hit or (
            gap >= self.conflict_high_gap and float(best_score) >= self.conflict_high_score
        )
        reranked = self.rerank_candidates(candidates)
        reranked_top = str(reranked[0]["id"]) if reranked else str(best_iid)

        if high_gap_conflict:
            decision = "accept_no_advance"
            self.stats["conflicts_accepted_no_advance"] += 1
            reject = False
            out_cands = list(candidates or [])
        else:
            decision = "to_unmatched"
            self.stats["conflicts_to_unmatched"] += 1
            reject = True
            out_cands = reranked

        log_entry = {
            "section": self.section,
            "page": str(page or ""),
            "anchor_id": self.anchor_base_id,
            "candidate_id": str(best_iid),
            "candidate_base_id": cand_base,
            "visual_score": round(float(best_score), 4),
            "gap": round(gap, 4),
            "penalty": round(pen, 4),
            "decision": decision,
            "reranked_top_id": reranked_top,
        }
        self.conflict_logs.append(log_entry)
        logger.info(
            "seq_conflict: section=%s anchor_id=%s candidate_id=%s visual_score=%.4f gap=%.4f penalty=%.4f decision=%s reranked_top=%s",
            self.section,
            self.anchor_base_id,
            best_iid,
            float(best_score),
            gap,
            pen,
            decision,
            reranked_top,
        )
        return {
            "conflict": True,
            "reject": reject,
            "advance_allowed": False,
            "penalty": pen,
            "decision": decision,
            "candidates": out_cands,
            "log_entry": log_entry,
        }

    def observe_accepted(
        self,
        accepted_iid: str,
        best_score: float,
        other_best: float,
        *,
        is_manual_assigned: bool = False,
        advance_allowed: bool = True,
    ) -> None:
        """
        记录一张通过视觉闸门被接受的卡片，用于预热计数与锚点推进：
        - 预热期：连续 16 张符合品质排序规矩后启用约束，避开开头 4~5 件新件置顶段；
        - 激活期：仅高置信卡或手动 assign 确认过的件推进锚点，同基础件的原色/焕新/进化不推进锚点。
        """
        if not self.enabled:
            return
        res = self.sort_key_fn(str(accepted_iid))
        if res is None:
            return
        ckey, cbase = res
        self._accepted_seen += 1
        gap = float(best_score) - float(other_best)
        is_assigned_hit = bool(is_manual_assigned or cbase in self.assigned_base_ids)
        is_high_conf = is_assigned_hit or (
            float(best_score) >= self.high_conf_score and gap >= self.high_conf_gap
        )

        if not self.active:
            if self._warmup_prev_key is None:
                self._warmup_streak = 1
                self._warmup_prev_key = ckey
                self._warmup_prev_base = cbase
                if is_high_conf:
                    self._warmup_anchor_key = ckey
                    self._warmup_anchor_base = cbase
            elif cbase == self._warmup_prev_base or ckey > self._warmup_prev_key:
                self._warmup_streak += 1
                self._warmup_prev_key = ckey
                self._warmup_prev_base = cbase
                if is_high_conf:
                    self._warmup_anchor_key = ckey
                    self._warmup_anchor_base = cbase
            else:
                # 预热期间出现逆序（例如置顶新件结束切入正序段，或非品质排序）：重新起算连续合规段
                self._warmup_streak = 1
                self._warmup_prev_key = ckey
                self._warmup_prev_base = cbase
                self._warmup_anchor_key = ckey if is_high_conf else None
                self._warmup_anchor_base = cbase if is_high_conf else ""

            if self._warmup_streak > self._max_streak:
                self._max_streak = self._warmup_streak

            if self._warmup_streak >= self.warmup_run_len:
                self.active = True
                self.stats["activated"] = 1
                if self._warmup_anchor_key is not None:
                    self.anchor_key = self._warmup_anchor_key
                    self.anchor_base_id = self._warmup_anchor_base
                else:
                    self.anchor_key = self._warmup_prev_key
                    self.anchor_base_id = self._warmup_prev_base
                logger.info(
                    "seq_align activated: section=%s after_accepted=%d streak=%d anchor_id=%s",
                    self.section,
                    self._accepted_seen,
                    self._warmup_streak,
                    self.anchor_base_id,
                )
            return

        if not advance_allowed:
            return
        if self.anchor_key is None:
            if is_high_conf:
                self.anchor_key = ckey
                self.anchor_base_id = cbase
                self.stats["anchor_advances"] += 1
            return
        # 同基础件（原色/焕新/进化）不推进锚点
        if cbase == self.anchor_base_id:
            return
        if ckey > self.anchor_key and is_high_conf:
            self.anchor_key = ckey
            self.anchor_base_id = cbase
            self.stats["anchor_advances"] += 1

    def finalize_summary(self) -> dict[str, Any]:
        """分区结束时输出可复盘摘要；若启用但未满 16 张连续合规，记日志说明整区未启用。"""
        if self.enabled and not self.active:
            logger.info(
                "seq_align not activated (disabled for section): section=%s max_streak=%d/%d accepted=%d",
                self.section,
                self._max_streak,
                self.warmup_run_len,
                self._accepted_seen,
            )
        return {
            "section": self.section,
            "enabled": self.enabled,
            "activated": self.active,
            "warmup_run_len": self.warmup_run_len,
            "max_streak": self._max_streak,
            "accepted_seen": self._accepted_seen,
            "final_anchor_id": self.anchor_base_id,
            "stats": dict(self.stats),
            "conflicts": list(self.conflict_logs),
        }
