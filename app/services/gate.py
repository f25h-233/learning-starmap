"""闸门：提问前的一层文本过滤器。**不调模型、不动 tutor 状态机。**

## 为什么这里一行模型调用都没有

spec §7.1 与 observe.py 的既有纪律：任何依赖模型主动上报的计数，在真实使用
中会静默永不触发（对标项目实测）。闸门的三种状态（先试一步 / 递卡 / 跳转）
全部由本模块的确定性代码产出。

## 打分为什么要 IDF 加权

第一版用「命中IDF和 / 文档top8IDF和」，对短标题系统性给满分：《Γ函数》只有
两个 gram（Γ函、函数），query 里出现「函数」就判 1.0 —— 实测几乎所有数学提问
都判给《Γ函数》。修正为「命中 / 节点自身全部 gram」并加 IDF 硬门槛：
`idf(函数)=1.82`、`idf(拉格)=4.79`，泛词自然过不了门槛。

## 为什么触发文本不是必要条件

卡 #15 的 trigger 是「准备用洛必达，且分母里出现 sin x，同时 x→∞」——这是
**解题中的症状**。而用户真实提问是「洛必达法则用之前要检查什么」——疑问句。
体裁错配。按 spec 字面做「节点+触发双命中」实测 13.2%，且拦到了「我懂了。
先把这个抛开……」。触发命中只作加分项。
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, field

from .. import store

# ── 枚举与常量 ────────────────────────────────────────────────────────

#: 闸门决策原因的**封闭枚举**。自由文本无法聚合，gate_log 就回答不了
#: 「为什么没拦」（spec 出口标准 4）。DB 不加 CHECK —— 加了将来加新原因
#: 就要再来一次重建表的迁移（GC15）。
REASONS = (
    "blocked",
    "no_session",
    "cooldown",
    "has_image",
    "no_question",
    "no_node_hit",
    "ambiguous",
    "node_no_strong_card",
    "low_information",
    "low_cover",
    "no_nodes",
    "qa_mode",
    "teach_mode",    # 2026-12-13：教学档与答疑一样整条绕行闸门，reason 分开记
)

#: 强信号（与 digest.STRONG_SIGNALS 同口径）。只有这两种卡值得拦。
STRONG_SIGNALS = ("error_corrected", "stuck_then_solved")

#: 递卡的优先级：错过的 > 卡过的 > 其它。同档内按分数降序。
#: 后两档当前**进不来**（`_eligible_cards` 只放行 STRONG_SIGNALS）；留着是
#: 为了将来放宽信号范围时排序逻辑不用重写。
SIGNAL_PRIORITY = {
    "error_corrected": 0,
    "stuck_then_solved": 1,
    "self_derived": 2,
    "transferable": 3,
}

#: 界面上显示的中文标签。**只用于渲染，不改卡片存储值。**
#: `render()` 通用查表；当前只有 error_corrected / stuck_then_solved 进得来。
SIGNAL_LABEL = {
    "error_corrected": "你错过的",
    "stuck_then_solved": "你卡过的",
    "self_derived": "你自己悟的",
    "transferable": "可迁移的",
    "context_only": "仅上下文",
}

#: 三档阈值。两个数是一对，不单独暴露（见 load_config 的注释）。
STRICTNESS_LEVELS = {
    "loose": (0.40, 1.5),
    "medium": (0.50, 2.0),
    "tight": (0.65, 2.5),
}

#: 歧义比：top1 分数不到 top2 的 1.25 倍就不拦。
#: 递错卡比不递更糟 —— 用户问 A 你递 B，他会觉得系统没在看。
AMBIGUITY_RATIO = 1.25

#: 「已在输出」的强完成标记。**只收无歧义的**。
#: 曾把「原来」放进来，结果「原来表达式的运算结果……不是相等的吗」被误判成陈述。
DONE_MARKERS = (
    "我懂了", "我明白了", "我注意到了", "我发现了",
    "我想到", "我理解了", "搞清楚了", "我算出来了",
)

#: 否定前缀：DONE 词前面出现这些，「我懂了」不算「懂了」
NEGATIONS = ("不", "没", "别")

#: 疑问标记。**封闭结构**（问号 + 疑问代词），不做开放词表。
QUESTION_MARKERS = (
    "？", "?",
    "啥", "什么", "吗", "呢", "怎么", "为什么", "为啥", "如何", "怎样",
    "是不是", "能不能", "要不要", "对不对", "咋", "多少", "哪一", "哪个",
)

#: 中文高频虚词/泛词。**这张表承认「数学/编程学科里的通用 2 字词」本来
#: 就不携带知识点信息**，不是为了调参好看。
STOP_BIGRAMS = frozenset({
    "什么", "怎么", "为什", "这个", "那个", "一个", "一下", "我们", "你们",
    "可以", "不是", "就是", "还是", "或者", "但是", "因为", "所以", "如果",
    "然后", "现在", "已经", "还有", "没有", "这些", "那些", "这样", "那样",
    "多少", "如何", "时候", "问题", "觉得", "知道", "需要", "应该", "可能",
    "一样", "之前", "之后", "看到", "意思", "方法", "怎样", "为啥", "来着",
    "用的", "两个", "一般", "通常",
})

#: 中文里不承载内容的单字（含这些的 bigram 直接丢弃）
STOP_CHARS = frozenset("的了着过吗呢吧啊哦呀哈嗯")

#: 序号噪声：「第1章」「第一节」「一、」「4.4.1」「附录Ⅱ」「（一）」
_NOISE = re.compile(
    r"^(第[一二三四五六七八九十百零\d]+[章节部分]|"
    r"[一二三四五六七八九十]+、|"
    r"\d+(\.\d+)*\s*|"
    r"附录[ⅠⅡⅢⅣⅤ\d]?|"
    r"[（(][^）)]*[）)]\s*)+"
)
_CJK_RUN = re.compile(r"[一-鿿]+")
_ASCII_WORD = re.compile(r"[A-Za-z_][A-Za-z_0-9]{2,}")


# ── 数据结构 ──────────────────────────────────────────────────────────


@dataclass(frozen=True)
class GateConfig:
    strictness: str = "medium"
    node_cover: float = 0.50
    idf_floor: float = 2.0
    cooldown: bool = True


@dataclass(frozen=True)
class Decision:
    matched: bool
    reason: str
    node_id: int | None = None
    node_title: str | None = None
    cards: list[dict] = field(default_factory=list)
    score: float = 0.0
    node_cover: float = 0.50
    idf_floor: float = 2.0
    strictness: str = "medium"


# ── 文本处理 ──────────────────────────────────────────────────────────


def core_title(title: str) -> str:
    """去掉序号噪声，留下真正的内容词。"""
    return _NOISE.sub("", title or "").strip(" ·:：")


def grams(text: str) -> list[str]:
    """中文 bigram（跳过停用词与含虚词的）+ ASCII 单词（小写，≥3 字符）。

    **单字中文不产 gram**：单个汉字的信息量太低，「函」「数」这类会淹没一切。
    两个汉字的 bigram 已经能区分「极限/极值」「导数/倒数」。
    """
    out: list[str] = []
    for run in _CJK_RUN.findall(text or ""):
        for i in range(len(run) - 1):
            pair = run[i : i + 2]
            if pair in STOP_BIGRAMS:
                continue
            if any(ch in STOP_CHARS for ch in pair):
                continue
            out.append(pair)
    out.extend(w.lower() for w in _ASCII_WORD.findall(text or ""))
    return out


def is_question(text: str) -> bool:
    """这一轮是不是在**提问**（而不是在讲自己已经想明白的东西）。

    两个判据都是封闭集，不依赖领域词汇：
      1. 有问号，或有疑问代词/语气词
      2. 但**前半段**没有出现无歧义的「已在输出」标记

    「我不懂了，为什么 X」含子串「我懂了」——否定守卫要求 DONE 词前面 2 个
    字符里没有 不/没/别，否则不算。
    """
    raw = (text or "").strip()
    if not raw:
        return False
    head = raw[: max(1, len(raw) // 2)]
    for marker in DONE_MARKERS:
        start = 0
        while True:
            idx = head.find(marker, start)
            if idx < 0:
                break
            prefix = head[max(0, idx - 2) : idx]
            if not any(neg in prefix for neg in NEGATIONS):
                return False
            start = idx + 1
    return any(marker in raw for marker in QUESTION_MARKERS)


# ── IDF 索引（每次重建，不缓存） ──────────────────────────────────────
#
# 为什么不缓存：40 张卡 / 379 个节点的规模下，重建只要约 9ms，而缓存要保证
# 每个写节点/写卡的地方都触发失效 —— 漏一个就会递出一张已经被归档的卡。
# 过早优化在这里的代价远大于 9ms。


class _Index:
    __slots__ = ("node_grams", "card_text", "idf")

    def __init__(self, node_grams: dict[int, set[str]], card_text: dict[int, str],
                 idf: dict[str, float]) -> None:
        self.node_grams = node_grams
        self.card_text = card_text
        self.idf = idf


def _build_index(conn, subject_id: int) -> _Index:
    """把本学科的节点标题 + 卡文本拍成 IDF 索引。

    语料 = 379 个节点标题 + 本学科所有 active 招式卡（trigger_text + title）。
    这一份语料与用户提问的分布无关 —— 它衡量的是「一个词在**知识结构**里
    有多罕见」，而不是「在聊天里有多常见」。这是刻意的。
    """
    nodes = store.rows(
        conn,
        "SELECT id, title FROM node WHERE subject_id = ? AND status = 'active' "
        "  AND kind IN ('leaf','section')",
        (subject_id,),
    )
    cards = store.rows(
        conn,
        "SELECT c.id, c.title, c.trigger_text FROM card c "
        "JOIN card_node cn ON cn.card_id = c.id AND cn.role = 'primary' "
        "WHERE c.subject_id = ? AND c.status = 'active' AND c.card_type = 'move'",
        (subject_id,),
    )

    node_grams: dict[int, set[str]] = {}
    for node in nodes:
        gs = set(grams(core_title(node["title"])))
        if gs:
            node_grams[int(node["id"])] = gs

    card_text: dict[int, str] = {}
    for card in cards:
        text = (card.get("trigger_text") or "") + " " + (card.get("title") or "")
        card_text[int(card["id"])] = text

    doc_grams: list[set[str]] = [g for g in node_grams.values()]
    doc_grams.extend(set(grams(t)) for t in card_text.values())

    df: dict[str, int] = {}
    for gs in doc_grams:
        for g in gs:
            df[g] = df.get(g, 0) + 1
    total = len(doc_grams) or 1
    idf = {g: math.log((total + 1) / (count + 0.5)) for g, count in df.items()}
    return _Index(node_grams, card_text, idf)


def _cover(query_grams: set[str], doc_grams: set[str], idf: dict[str, float],
           floor: float) -> tuple[float, list[str], bool]:
    """(覆盖率, 命中词, 是否有信息量).

    覆盖率 = 命中 gram 的 IDF 和 / 文档全部 gram 的 IDF 和。
    分母用**文档自身**而不是 top-k：短标题不再因分母小而被系统性抬高。
    """
    hit = doc_grams & query_grams
    if not hit:
        return 0.0, [], False
    informative = max(idf.get(g, 0.0) for g in hit) >= floor
    denom = sum(idf.get(g, 0.0) for g in doc_grams) or 1.0
    score = sum(idf.get(g, 0.0) for g in hit) / denom
    ranked = sorted(hit, key=lambda g: -idf.get(g, 0.0))
    return score, ranked, informative


# ── 配置（GC28：非法值必须报出来，不许静默回落） ──────────────────────

KEY_STRICTNESS = "gate_strictness"

#: 单点覆盖。**只给调试与校准用**，正式路径走 strictness 档位。
#: 两个数一起暴露会让用户以为可以独立调，而它们互相作用。
KEY_NODE_COVER = "gate_node_cover"
KEY_IDF_FLOOR = "gate_idf_floor"


def load_config(conn) -> tuple[GateConfig, list[str]]:
    """读档位并校验。第二个返回值是**不合法的键名**（页面要显示出来）。

    只暴露一个「松紧度」档位，内部映射到一对阈值。理由：用户不知道怎么调
    IDF 门槛，两个参数互相作用，单独调一个会让行为不可预测。
    """
    errors: list[str] = []
    raw = (store.get_config(conn, KEY_STRICTNESS, "medium") or "medium").strip().lower()
    if raw not in STRICTNESS_LEVELS:
        errors.append(KEY_STRICTNESS)
        raw = "medium"
    node_cover, idf_floor = STRICTNESS_LEVELS[raw]

    # 校准脚本/调试用：允许单点覆盖，但必须校验范围
    raw_cover = store.get_config(conn, KEY_NODE_COVER, None)
    if raw_cover not in (None, ""):
        try:
            value = float(raw_cover)
        except ValueError:
            errors.append(KEY_NODE_COVER)
        else:
            if 0.0 < value <= 1.0:
                node_cover = value
            else:
                errors.append(KEY_NODE_COVER)

    raw_floor = store.get_config(conn, KEY_IDF_FLOOR, None)
    if raw_floor not in (None, ""):
        try:
            value = float(raw_floor)
        except ValueError:
            errors.append(KEY_IDF_FLOOR)
        else:
            if 0.0 <= value <= 8.0:
                idf_floor = value
            else:
                errors.append(KEY_IDF_FLOOR)

    return GateConfig(raw, node_cover, idf_floor, True), errors


def last_was_gate(conn, session_id: int) -> bool:
    return store.latest_gate_meta(conn, session_id) is not None


# ── 决策 ──────────────────────────────────────────────────────────────


def decide(conn, session_id: int, text: str, *, has_images: bool = False) -> Decision:
    """这一轮要不要拦。**只读，不写任何表。**

    调用方（`chat.stream_turn`）必须在 `tutor.note_user_turn()` **之前**调用
    本函数：命中时整轮结束，状态机一个字段都不改。否则用户问「罗尔定理是啥
    来着」会被 `is_no_info` 记成一次零信息失败 —— 那是错的，他明明提出了
    一个具体问题。

    每一轮都会返回一个 Decision（含放行），`record()` 据此写 gate_log。
    只记拦截会让校准脚本把「放行」误算成「没跑」（GC41）。
    """
    cfg, _errors = load_config(conn)
    session = store.get_session(conn, session_id)
    if session is None:
        return _pass(cfg, "no_session")
    subject_id = session.get("subject_id")
    if subject_id is None:
        return _pass(cfg, "no_session")

    # 1. 冷却：上一轮已经是闸门 → 放行。用户必须有机会回应。
    #    放在 decide 里面而不是调用方，是为了让 gate_log 能记下「这轮在冷却」
    #    （见 GC41）。
    if cfg.cooldown and last_was_gate(conn, session_id):
        return _pass(cfg, "cooldown")

    # 2. 带图 → 放行。decide 只看文本，看不见图里的式子；用户贴题时
    #    要的是「解这道题」，不是被考记忆。
    if has_images:
        return _pass(cfg, "has_image")

    # 3. 问句判据
    if not is_question(text):
        return _pass(cfg, "no_question")

    # 4. 节点匹配
    index = _build_index(conn, int(subject_id))
    if not index.node_grams:
        # 语义是「本学科根本没有 leaf/section 节点」，不是「节点上没有卡」。
        # 后者走 `node_no_strong_card`（`_eligible_cards` 返回空）。
        return _pass(cfg, "no_nodes")

    query_grams = set(grams(text))
    hits: list[tuple[float, int]] = []
    for node_id, doc_grams in index.node_grams.items():
        score, _matched, informative = _cover(query_grams, doc_grams, index.idf, cfg.idf_floor)
        if not informative:
            continue
        if score >= cfg.node_cover:
            hits.append((score, node_id))

    if not hits:
        # 区分三种「没命中」——它们的调参方向完全不同：
        #   no_node_hit     : 一个 gram 都没重叠（话题完全不在知识树里）
        #   low_information : 有重叠，但全是泛词（idf 全部低于门槛）
        #   low_cover       : 命中了有信息量的词，但覆盖率没到阈值（阈值高低问题）
        # ⚠️ 旧实现只问「有没有任何 gram 重叠」就报 low_information，真实库
        #    14/14 全是误标：那 14 条都含 idf≥2 的词，属于 low_cover。
        any_overlap = False
        any_informative = False
        for doc_grams in index.node_grams.values():
            _score, _matched, informative = _cover(
                query_grams, doc_grams, index.idf, cfg.idf_floor
            )
            if doc_grams & query_grams:
                any_overlap = True
            if informative:
                any_informative = True
        if not any_overlap:
            reason = "no_node_hit"
        elif not any_informative:
            reason = "low_information"
        else:
            reason = "low_cover"
        return _pass(cfg, reason)

    hits.sort(reverse=True)

    # 5. 歧义：top1 不够突出就放行。递错卡比不递更糟。
    if len(hits) > 1 and hits[1][0] > 0 and hits[0][0] < hits[1][0] * AMBIGUITY_RATIO:
        return _pass(cfg, "ambiguous")

    best_score, node_id = hits[0]
    node = store.node_by_id(conn, node_id)
    node_title = str(node["title"]) if node else ""

    # 6. 强信号卡（排除「自己悟的」——设计 §7.3：闸门只覆盖借外物的）
    cards = _eligible_cards(conn, node_id, text, index, cfg)
    if not cards:
        return _pass(cfg, "node_no_strong_card", node_id=node_id, node_title=node_title,
                     score=best_score)

    return Decision(
        matched=True,
        reason="blocked",
        node_id=node_id,
        node_title=node_title,
        cards=cards,
        score=round(best_score, 4),
        node_cover=cfg.node_cover,
        idf_floor=cfg.idf_floor,
        strictness=cfg.strictness,
    )


def _pass(cfg: GateConfig, reason: str, *, node_id: int | None = None,
          node_title: str | None = None, score: float = 0.0) -> Decision:
    return Decision(
        matched=False, reason=reason, node_id=node_id, node_title=node_title,
        score=round(score, 4), node_cover=cfg.node_cover,
        idf_floor=cfg.idf_floor, strictness=cfg.strictness,
    )


def bypass(conn, reason: str = "qa_mode") -> Decision:
    """构造一个「这一轮不走闸门」的决策，但仍交给 `record()` 留痕。

    答疑档与教学档用它：`decide()` 一次都不调（它要读节点表、算 IDF，对这两档
    是无意义开销），但 `record()` 照写一行 pass —— 复盘时能看见「这一轮是答疑/
    教学档，不是闸门漏判」。`strictness` 读真实配置，让留痕记录的是当时实际生效的档。
    """
    cfg, _ = load_config(conn)
    return Decision(
        matched=False, reason=reason, node_cover=cfg.node_cover,
        idf_floor=cfg.idf_floor, strictness=cfg.strictness,
    )


def _eligible_cards(conn, node_id: int, text: str, index: _Index,
                    cfg: GateConfig) -> list[dict]:
    """这个节点上值得递出去的卡，已按「信号优先级 → 分数」排序。

    只收 primary + active + move + 强信号 + 非 self。`store.node_cards` 返回
    primary 与 related 两种边，**related 不参与出题**：它是给星图连线用的，
    接进来会让《列表操作》借到 `len()` / `for` / `return` 这些不属于它的卡。
    触发命中作为**加分**（不是条件）：它写作「解题中的症状」，在疑问句上
    天然弱，但命中的确说明这张卡更该递。
    """
    pool = store.node_cards(conn, node_id, statuses=("active",))
    query_grams = set(grams(text))
    out: list[dict] = []
    for card in pool:
        if str(card.get("role") or "") != "primary":
            continue          # related 边是给星图连线的，不是给闸门出题的
        if str(card.get("card_type") or "") != "move":
            continue
        if str(card.get("source_kind") or "") != "borrowed":
            continue          # 自己悟的卡不参与闸门
        signal = str(card.get("signal") or "")
        if signal not in STRONG_SIGNALS:
            continue
        card_text = index.card_text.get(int(card["id"])) or (
            (card.get("trigger_text") or "") + " " + (card.get("title") or "")
        )
        trig_score, _hit, _inf = _cover(
            query_grams, set(grams(card_text)), index.idf, 0.0
        )
        item = dict(card)
        item["trigger_score"] = round(trig_score, 4)
        item["priority"] = SIGNAL_PRIORITY.get(signal, 9)
        out.append(item)
    out.sort(key=lambda c: (c["priority"], -float(c.get("trigger_score") or 0),
                            -(float(c.get("value_score") or 0))))
    return out


# ── 三段交互的文案（全部确定性，不经过模型） ──────────────────────────

#: 「先试一步」的提示。**只按 signal 分档，绝不用卡片正文生成** ——
#: 用 card.action 拼提示等于泄露答案（spec 出口标准 1：响应里出现
#: 「先试一步」而不是卡内容）。
_HINTS = {
    "error_corrected": "你上次是在这一步出错的，先想想当时错在哪。",
    "stuck_then_solved": "你上次在这卡住过，先想想当时是怎么绕过去的。",
}
_DEFAULT_HINT = "先说个大概，想不起来也没关系。"


def render(decision: Decision) -> dict:
    """第 1 态的文案 + 要显示的两个按钮。**不包含任何卡片正文。**

    返回结构给前端用，不要在这里拼 HTML —— 前端是纯 DOM 构造
    （`app.js` 顶部注释：不碰 innerHTML）。
    """
    if not decision.matched or not decision.cards:
        return {"text": "", "hint": "", "cards": []}
    top = decision.cards[0]
    signal = str(top.get("signal") or "")
    hint = _HINTS.get(signal, _DEFAULT_HINT)
    title = decision.node_title or "这个知识点"
    text = f"你问的是「{title}」这块。\n\n先别急着看 —— {hint}"
    return {
        "text": text,
        "hint": hint,
        "signal": signal,
        "signal_label": SIGNAL_LABEL.get(signal, ""),
        "cards": [
            {
                "id": int(card["id"]),
                "title": card.get("title") or "",
                "short_title": card.get("short_title") or "",
                "signal": card.get("signal") or "",
            }
            for card in decision.cards
        ],
    }


def render_card(card: dict) -> dict:
    """第 2 态的卡片正文。**这里才是唯一允许输出正文的地方。**

    跳转指向「旧会话的那一轮」，不是卡片详情页（设计 §9：元知识优先，
    会话第二）。`card.session_id` / `card.message_id` 是溯源字段；
    缺失时退回 `/card/<id>`。
    """
    session_id = card.get("session_id")
    message_id = card.get("message_id")
    if session_id and message_id:
        jump = f"/chat?session_id={int(session_id)}&msg={int(message_id)}"
        jump_label = "回到当时那一轮"
    else:
        jump = f"/card/{int(card['id'])}"
        jump_label = "打开这张卡"
    return {
        "id": int(card["id"]),
        "title": card.get("title") or "",
        "short_title": card.get("short_title") or "",
        "signal": card.get("signal") or "",
        "signal_label": SIGNAL_LABEL.get(str(card.get("signal") or ""), ""),
        "trigger": card.get("trigger_text") or "",
        "action": card.get("action") or "",
        "product": card.get("product") or "",
        "failure": card.get("failure") or "",
        "jump": jump,
        "jump_label": jump_label,
    }


# ── 落库（GC41：每一轮都写，含放行） ──────────────────────────────────
#
# ⚠️ 用 `store.insert` / `store.utcnow`，**不要** `from ..db import insert`：
#    `store.py` 顶部已经 `from .db import insert, one, rows, scalar, utcnow, ...`
#    重导出过，gate.py 走 store 这一层就少一条绕过数据访问层的路径。


def record(conn, decision: Decision, *, session_id: int,
           message_id: int | None = None, phase: str | None = None) -> int:
    """写一行 gate_log。**每一轮都写**，放行也写。

    只记拦截会让校准脚本把「放行」误算成「没跑」，也会让 observe.gate_uses
    退化成「拦了几次」——而它的语义是「闸门有没有在跑」。

    `matched_card_ids` 存**全部**命中的卡（不是只有 top1）：事后复盘要能看到
    「当时还有哪些卡匹配上了」。
    """
    payload = json.dumps([int(c["id"]) for c in decision.cards], ensure_ascii=False)
    with conn:
        return store.insert(
            conn,
            "gate_log",
            {
                "session_id": session_id,
                "message_id": message_id,
                "problem_id": None,
                "matched_card_ids": payload,
                "decision": "block" if decision.matched else "pass",
                "score": decision.score,
                "reason": decision.reason,
                "threshold": decision.node_cover,
                "strictness": decision.strictness,
                "phase": phase,
                "created_at": store.utcnow(),
            },
        )


def card_for(conn, gate_log_id: int) -> dict | None:
    """按 gate_log 取**拦截那一刻**选定的那张卡。

    不在点击时重算匹配 —— 用户点「直接看卡」时没有输入文本，重算必然为空。
    卡片身份在拦截时就定死在 matched_card_ids 里（排序后的第一张）。
    """
    row = store.one(conn, "SELECT * FROM gate_log WHERE id = ?", (gate_log_id,))
    if row is None:
        return None
    try:
        ids = json.loads(row.get("matched_card_ids") or "[]")
    except Exception:
        return None
    if not ids:
        return None
    card = store.get_card(conn, int(ids[0]))
    if card is None or str(card.get("status")) != "active":
        return None
    return card


def _node_for_card(conn, card: dict) -> int | None:
    """卡片的主节点。evidence.node_id 靠它派生，不给 gate_log 加列。"""
    nodes = store.card_nodes(conn, int(card["id"]))
    for node in nodes:
        if str(node.get("role")) == "primary":
            return int(node["id"])
    return int(nodes[0]["id"]) if nodes else None


def _existing_evidence(conn, kind: str, session_id: int, message_id: int | None) -> int | None:
    row = store.one(
        conn,
        "SELECT id FROM evidence WHERE kind = ? AND session_id = ? "
        "  AND COALESCE(message_id, -1) = COALESCE(?, -1) LIMIT 1",
        (kind, session_id, message_id),
    )
    return int(row["id"]) if row else None


def apply_attempt(conn, gate_log_id: int, *, session_id: int) -> dict:
    """用户点「我想出来了」。写 gate_attempt(grade=1)，**幂等**（GC39）。

    M2 只写不读：FSRS 在 M4 才接，S 不会变、卡的亮度不会变。M2 兑现的
    只是「记账」这一半（spec §7 使用证据那一侧要靠真实使用累积）。
    """
    row = store.one(conn, "SELECT * FROM gate_log WHERE id = ?", (gate_log_id,))
    if row is None:
        raise ValueError(f"闸门记录不存在：{gate_log_id}")
    existing = _existing_evidence(conn, "gate_attempt", session_id, row.get("message_id"))
    if existing is not None:
        return {"ok": True, "already": True, "evidence_id": existing}
    card = card_for(conn, gate_log_id)
    evidence_id = store.add_evidence(
        conn, "gate_attempt",
        card_id=int(card["id"]) if card else None,
        node_id=_node_for_card(conn, card) if card else None,
        session_id=session_id,
        message_id=row.get("message_id"),
        grade=1.0,
        grade_kind="binary",
        detail=f"gate_log={gate_log_id}",
        source="user",          # 用户按钮点的，不是模型判的
    )
    return {"ok": True, "already": False, "evidence_id": evidence_id}


def apply_open(conn, gate_log_id: int, *, session_id: int) -> dict | None:
    """用户点「直接看卡」。写 gate_open(grade=NULL)，**幂等**（GC39）。

    grade 必须是 NULL 不是 0（GC7 / D2）：写成 0 会让 FSRS 把「点开看了一
    眼」当成「没想起来」，直接污染 M4 的衰减模型。
    """
    row = store.one(conn, "SELECT * FROM gate_log WHERE id = ?", (gate_log_id,))
    if row is None:
        raise ValueError(f"闸门记录不存在：{gate_log_id}")
    card = card_for(conn, gate_log_id)
    if card is None:
        return None
    existing = _existing_evidence(conn, "gate_open", session_id, row.get("message_id"))
    if existing is None:
        store.add_evidence(
            conn, "gate_open",
            card_id=int(card["id"]),
            node_id=_node_for_card(conn, card),
            session_id=session_id,
            message_id=row.get("message_id"),
            grade=None,             # GC7：接触 ≠ 提取
            grade_kind="none",
            detail=f"gate_log={gate_log_id}",
            source="user",
        )
    return card
