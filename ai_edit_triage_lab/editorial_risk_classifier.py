"""EditorialRiskClassifier: Multi-horizon advisory cue analyzer separating surface AI triggers from protected academic prose."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from enum import Enum
from typing import Dict, List, Sequence, Tuple

from .manuscript_context_reader import EditorialPacket, GroupedCandidate, ManuscriptParagraph


class HorizonTier(str, Enum):
    LOCAL_PARAGRAPH = "local_paragraph"
    CROSS_SECTION_EMPIRICAL = "cross_section_empirical"
    LONG_RANGE_COHERENCE = "long_range_coherence"


@dataclass(frozen=True)
class PatternRule:
    tag: str
    category: str  # "surface_cue" | "protection_cue"
    horizon: HorizonTier
    regex: re.Pattern[str]
    weight: int


@dataclass(frozen=True)
class CandidateRiskProfile:
    candidate_id: str
    horizon: str
    surface_cue_tags: Tuple[str, ...]
    protection_tags: Tuple[str, ...]
    no_edit_lock_risk: str  # "high" | "moderate" | "low"
    distant_anchor_refs: Tuple[str, ...]
    advisory_note: str

    def to_dict(self) -> Dict[str, object]:
        return asdict(self)


SURFACE_RULES: Tuple[PatternRule, ...] = (
    PatternRule(
        tag="macro_grandiose_opening",
        category="surface_cue",
        horizon=HorizonTier.LOCAL_PARAGRAPH,
        regex=re.compile(
            r"(?:值得注意的是|在当今.{0,12}(?:时代|背景|格局)|宏阔|日新月异|前所未有的.{0,8}视角|深刻揭示了.{0,8}奥秘|in\s+today'?s\s+rapidly\s+evolving)",
            re.IGNORECASE,
        ),
        weight=3,
    ),
    PatternRule(
        tag="stacked_transition_filler",
        category="surface_cue",
        horizon=HorizonTier.LOCAL_PARAGRAPH,
        regex=re.compile(
            r"(?:总而言之.{0,4}综上所述|综上所述.{0,4}不言而喻|毫无疑问.{0,6}总而言之|毋庸置疑.{0,6}显而易见|moreover[,\s]+furthermore|in\s+conclusion[,\s]+to\s+summarize)",
            re.IGNORECASE,
        ),
        weight=3,
    ),
    PatternRule(
        tag="unsubstantiated_hyperbole",
        category="surface_cue",
        horizon=HorizonTier.CROSS_SECTION_EMPIRICAL,
        regex=re.compile(
            r"(?:彻底颠覆|彻底改写|具有划时代意义|无可争议地证明|极具震撼力|里程碑式的突破|revolutionizes|unquestionably\s+proves|groundbreaking\s+paradigm)",
            re.IGNORECASE,
        ),
        weight=3,
    ),
    PatternRule(
        tag="prescriptive_overreach",
        category="surface_cue",
        horizon=HorizonTier.CROSS_SECTION_EMPIRICAL,
        regex=re.compile(
            r"(?:应立即全面|必须强制|全面替代现有|一律取消|亟须在全国范围强制推行|must\s+immediately\s+mandate|should\s+universally\s+replace)",
            re.IGNORECASE,
        ),
        weight=4,
    ),
    PatternRule(
        tag="ordinal_surface_trigger",
        category="surface_cue",
        horizon=HorizonTier.LONG_RANGE_COHERENCE,
        regex=re.compile(r"(?:其一|其二|其三|第一，|第二，|第三，|首先|其次|再次|最后|firstly|secondly)", re.IGNORECASE),
        weight=1,
    ),
)

PROTECTION_RULES: Tuple[PatternRule, ...] = (
    PatternRule(
        tag="formal_definition",
        category="protection_cue",
        horizon=HorizonTier.LOCAL_PARAGRAPH,
        regex=re.compile(
            r"(?:定义为|界定为|是指|操作性定义|概念边界|defined\s+as|operationalized\s+as|refers\s+specifically\s+to)",
            re.IGNORECASE,
        ),
        weight=4,
    ),
    PatternRule(
        tag="null_or_negative_finding",
        category="protection_cue",
        horizon=HorizonTier.LOCAL_PARAGRAPH,
        regex=re.compile(
            r"(?:未见显著|无统计学差异|未达到统计学显著|并未观察到|并非|不能推出|not\s+statistically\s+significant|no\s+significant\s+difference|null\s+association)",
            re.IGNORECASE,
        ),
        weight=4,
    ),
    PatternRule(
        tag="quantitative_evidence_anchor",
        category="protection_cue",
        horizon=HorizonTier.LOCAL_PARAGRAPH,
        regex=re.compile(
            r"(?:\bp\s*[<=>]\s*0?\.\d+|\bn\s*=\s*\d+|95%\s*CI|\b(?:HR|OR|RR)\s*=\s*\d|\b\d+(?:\.\d+)?\s*(?:%|mg/dL|mM|mmol|μM|Hz|ms|km))",
            re.IGNORECASE,
        ),
        weight=2,
    ),
    PatternRule(
        tag="scope_or_design_limitation",
        category="protection_cue",
        horizon=HorizonTier.CROSS_SECTION_EMPIRICAL,
        regex=re.compile(
            r"(?:仅适用于|受限于|不能直接外推|外推局限|观察性研究|横断面|单中心|样本量有限|restricted\s+to|limited\s+to|observational\s+design|cannot\s+extrapolate)",
            re.IGNORECASE,
        ),
        weight=4,
    ),
    PatternRule(
        tag="measurement_corroboration",
        category="protection_cue",
        horizon=HorizonTier.CROSS_SECTION_EMPIRICAL,
        regex=re.compile(
            r"(?:互证|相互印证|独立验证|灵敏度分析|对照检验|cross-validated|corroborated\s+by|sensitivity\s+analysis)",
            re.IGNORECASE,
        ),
        weight=3,
    ),
    PatternRule(
        tag="method_or_protocol_sequence",
        category="protection_cue",
        horizon=HorizonTier.LONG_RANGE_COHERENCE,
        regex=re.compile(
            r"(?:步骤|流程|阶段|机制链路|研究内容分|依次|先后|建模顺序|protocol\s+stage|sequential\s+steps)",
            re.IGNORECASE,
        ),
        weight=4,
    ),
    PatternRule(
        tag="ethics_clinical_or_value_guard",
        category="protection_cue",
        horizon=HorizonTier.LONG_RANGE_COHERENCE,
        regex=re.compile(
            r"(?:伦理|知情同意|隐私保护|匿名化|临床适用|价值立场|理论框架|研究命题|ethics\s+review|informed\s+consent|clinical\s+eligibility)",
            re.IGNORECASE,
        ),
        weight=4,
    ),
)

DISTANT_LIMITATION_SCAN = re.compile(
    r"(?:观察性|横断面|单中心|局限|外推|受限于|不能直接推广|伦理|知情同意|样本量有限|observational|cross-sectional|limitation|ethics)",
    re.IGNORECASE,
)


class EditorialRiskClassifier:
    """Computes non-binding advisory profiles for every candidate across local, cross-section, and long-range horizons."""

    def profile_packet(self, packet: EditorialPacket) -> Dict[str, CandidateRiskProfile]:
        distant_anchors = self._index_distant_guardrails(packet.paragraphs)
        return {
            cand.candidate_id: self._profile_candidate(cand, distant_anchors)
            for cand in packet.candidates
        }

    def _index_distant_guardrails(self, paragraphs: Sequence[ManuscriptParagraph]) -> List[Tuple[str, str]]:
        refs: List[Tuple[str, str]] = []
        for para in paragraphs:
            if DISTANT_LIMITATION_SCAN.search(para.text):
                refs.append((para.para_id, f"{para.para_id}({para.section_title[:16]}): {para.text[:72]}"))
        return refs

    def _profile_candidate(
        self,
        cand: GroupedCandidate,
        distant_anchors: Sequence[Tuple[str, str]],
    ) -> CandidateRiskProfile:
        span_text = cand.highlighted_span
        para_blob = f"{span_text} {cand.para_text}"

        surface_hits = [r for r in SURFACE_RULES if r.regex.search(span_text)]
        protection_hits = [r for r in PROTECTION_RULES if r.regex.search(para_blob)]

        if cand.is_ordinal_group and not any(r.tag == "method_or_protocol_sequence" for r in protection_hits):
            if re.search(r"(?:步骤|阶段|机制|流程|部分|环节|依次|衔接|顺序|stage|step|phase)", cand.para_text, re.IGNORECASE):
                protection_hits.append(PROTECTION_RULES[5])

        surface_tags = tuple(dict.fromkeys(r.tag for r in surface_hits))
        prot_tags = tuple(dict.fromkeys(r.tag for r in protection_hits))

        horizon = self._resolve_horizon(cand, surface_hits, protection_hits)
        prot_score = sum(r.weight for r in protection_hits)
        surf_score = sum(r.weight for r in surface_hits)

        if prot_score >= 4 or cand.is_ordinal_group:
            lock_risk = "high"
        elif prot_score >= 2:
            lock_risk = "moderate"
        else:
            lock_risk = "low"

        linked_refs: List[str] = []
        if "prescriptive_overreach" in surface_tags or horizon != HorizonTier.LOCAL_PARAGRAPH:
            linked_refs = [label for pid, label in distant_anchors if pid != cand.para_id][:3]

        advisory = self._compose_advisory(surface_tags, prot_tags, cand.is_ordinal_group, surf_score, prot_score)
        return CandidateRiskProfile(
            candidate_id=cand.candidate_id,
            horizon=horizon.value,
            surface_cue_tags=surface_tags,
            protection_tags=prot_tags,
            no_edit_lock_risk=lock_risk,
            distant_anchor_refs=tuple(linked_refs),
            advisory_note=advisory,
        )

    @staticmethod
    def _resolve_horizon(
        cand: GroupedCandidate,
        surface_hits: Sequence[PatternRule],
        protection_hits: Sequence[PatternRule],
    ) -> HorizonTier:
        all_horizons = {r.horizon for r in (*surface_hits, *protection_hits)}
        if cand.is_ordinal_group or HorizonTier.LONG_RANGE_COHERENCE in all_horizons:
            return HorizonTier.LONG_RANGE_COHERENCE
        if HorizonTier.CROSS_SECTION_EMPIRICAL in all_horizons:
            return HorizonTier.CROSS_SECTION_EMPIRICAL
        return HorizonTier.LOCAL_PARAGRAPH

    @staticmethod
    def _compose_advisory(
        surface_tags: Sequence[str],
        prot_tags: Sequence[str],
        is_group: bool,
        surf_score: int,
        prot_score: int,
    ) -> str:
        if is_group:
            return "Grouped intra-paragraph ordinals: evaluate semantic sequencing across all members as ONE unit; surface ordinal trigger is not an automatic defect."
        if "prescriptive_overreach" in surface_tags:
            return "Potential over-extrapolated prescription: verify against observational/limitation anchors in distant sections before deciding."
        if prot_score >= 4 and surf_score == 0:
            return "High no-edit protection risk: candidate carries definition, negative finding, limitation, or ethics boundary."
        if prot_score >= 2 and surf_score >= 3:
            return "Mixed span (surface framing adjacent to substantive facts): if judged 应修改, specify narrow wrapper removal and preserve core facts."
        if surf_score >= 3:
            return "Elevated surface-filler cue: verify in surrounding context whether span conveys irreplaceable domain information."
        return "Inspect local and cross-section functional role before assigning strict binary verdict."
