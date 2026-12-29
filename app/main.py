"""学习星图 · 服务端入口。

一个进程、一套 Python 依赖、一份 SQLite。手机/电脑浏览器访问同一个地址就是同一份数据。
"""

from __future__ import annotations

import base64
import json
import mimetypes
import os
import sys
import uuid
from pathlib import Path
from typing import Any

from fastapi import BackgroundTasks, Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field

from . import config, db, embed, store
from .services import cards as cards_svc
from .services import digest as digest_svc
from .services import gate as gate_svc
from .services import indexer as indexer_svc
from .services import observe as observe_svc
from .services import quiz as quiz_svc
from .services import chat as chat_svc
from .services import chatmode as chatmode_svc
from .services import materials as materials_svc
from .services import receipt as receipt_svc
from .services import search as search_svc
from .services import tree as tree_svc
from .services import themes as themes_svc
from .services import tutor as tutor_svc

ROOT = Path(__file__).resolve().parent.parent
TEMPLATES = Jinja2Templates(directory=str(ROOT / "templates"))

def _enrich(messages: list[dict]) -> list[dict]:
    out: list[dict] = []
    for message in messages:
        item = dict(message)
        try:
            parts = json.loads(message["parts_json"]) if message.get("parts_json") else []
        except Exception:
            parts = []
        images = []
        for part in parts:
            if part.get("type") == "image" and part.get("path"):
                images.append(part["path"])
            elif part.get("type") == "image_url":  # 早期版本存的是 base64，兼容一下
                images.append((part.get("image_url") or {}).get("url"))
        item["images"] = [src for src in images if src]
        try:
            meta = json.loads(message["meta_json"]) if message.get("meta_json") else {}
        except Exception:
            meta = {}
        item["reasoning"] = meta.get("reasoning")
        item["elapsed_s"] = round(meta["elapsed_ms"] / 1000) if meta.get("elapsed_ms") else None
        # 闸门消息的按钮靠它渲染（chat.html）。老消息没有 meta / 老版本 meta 里
        # 没有 gate 键 → None，模板 `{% if m.gate %}` 自然不渲染。
        item["gate"] = meta.get("gate") if isinstance(meta.get("gate"), dict) else None
        # 截断标记跟着消息走：刷新/换设备打开也还看得见「这句是断的」。
        item["truncated"] = bool(meta.get("truncated"))
        item["max_tokens"] = meta.get("max_tokens")
        out.append(item)
    return out


def _gate_card_text(card: dict) -> str:
    """把卡片正文拼成一条消息。**信噪比优先**：先给「什么时候用 / 怎么做」，
    其余字段有才给。不写「以下是」这种垫词。"""
    lines = [card.get("title") or ""]
    if card.get("trigger"):
        lines.append(f"\n什么时候用：{card['trigger']}")
    if card.get("action"):
        lines.append(f"\n怎么做：{card['action']}")
    if card.get("product"):
        lines.append(f"\n该得到：{card['product']}")
    if card.get("failure"):
        lines.append(f"\n什么时候它不灵：{card['failure']}")
    return "\n".join(part for part in lines if part.strip())


def _capture_image_parts(settings: config.Settings, sources: list[str]) -> list[dict]:
    """选区里的 <img src> → 模型能吃的 image parts。拿不到就 ValueError（明确报错）。"""
    parts: list[dict] = []
    root = settings.images_dir.resolve()
    for raw in sources:
        text = str(raw).strip()
        if text.startswith("/media/"):
            name = text[len("/media/"):]
        elif text and "/" not in text and "\\" not in text and ":" not in text:
            name = text
        else:
            raise ValueError(f"选区里的图片只接受 /media/<name>：{raw}")
        if not name or Path(name).name != name:
            raise ValueError(f"选区里的图片地址不合法：{raw}")
        path = (root / name).resolve()
        try:
            path.relative_to(root)
        except ValueError as exc:
            raise ValueError(f"选区里的图片不在 data/images 下：{raw}") from exc
        if not path.is_file():
            raise ValueError(f"选区里的图片找不到：{raw}")
        mime = mimetypes.guess_type(path.name)[0] or "image/png"
        data = base64.b64encode(path.read_bytes()).decode("ascii")
        parts.append(
            {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{data}"}}
        )
    return parts


def _run_extraction(settings: config.Settings, session_id: int) -> None:
    """后台抽卡：答完先回，卡慢慢长。用自己的连接——请求那条已经关了。"""
    conn = db.connect(settings.db_path)
    try:
        cards_svc.extract_from_turn(conn, settings, session_id)
    except Exception as exc:  # 抽卡失败不能影响已经发出去的答案
        print(f"[extract] 会话 {session_id} 抽卡失败：{exc}", file=sys.stderr)
    finally:
        conn.close()


def _asset_version() -> str:
    """静态文件的 mtime 当版本号：改了 JS/CSS 浏览器就会重新拉，不会拿旧的。"""
    stamp = 0
    for name in ("app.js", "app.css"):
        path = ROOT / "static" / name
        if path.is_file():
            stamp = max(stamp, int(path.stat().st_mtime))
    return str(stamp)


ASSET_VERSION = _asset_version()

SIGNAL_LABELS = {
    "error_corrected": "纠错——你原来的做法被推翻了",
    "stuck_then_solved": "卡住之后通了",
    "self_derived": "你自己推出来的",
    "transferable": "能迁移到别的题",
    "context_only": "只是聊到过",
}


SEED_SUBJECTS = [
    ("math", "高等数学", "同济《高等数学》上下册 + 考研数学一的范围"),
    ("python", "Python", "从语法到工程习惯"),
]


class SessionIn(BaseModel):
    subject_id: int | None = None
    title: str | None = None


class TurnIn(BaseModel):
    text: str = ""
    extract: bool = True
    mode: str | None = None
    image_paths: list[str] = Field(default_factory=list)


# ⚠️ 必须定义在模块级（理由同 TutorIn：PEP 563）。
class QuizCreateIn(BaseModel):
    subject_id: int | None = None
    n: int = 3
    request_text: str = ""
    session_id: int | None = None


class QuizAnswerIn(BaseModel):
    text: str = ""
    image_paths: list[str] = Field(default_factory=list)


# ⚠️ 与 TutorIn 同理：必须在模块级（PEP 563 下函数内定义的模型拿不到注解）。
class ChatModeIn(BaseModel):
    mode: str


class CaptureIn(BaseModel):
    session_id: int
    text: str = ""
    note: str = ""
    message_id: int | None = None
    images: list[str] = Field(default_factory=list)


class NodeIn(BaseModel):
    subject_id: int
    parent_id: int
    title: str
    summary: str | None = None


class TierIn(BaseModel):
    tier: str


# ⚠️ 必须定义在模块级：本文件有 `from __future__ import annotations`，
# 函数内定义的模型类，FastAPI 在运行时解析不到注解（PEP 563 下局部名字不进
# 模块命名空间）→ 它会把 `payload` 当成 query 参数，POST 直接 422。
class TutorIn(BaseModel):
    enabled: bool


class EscapeIn(BaseModel):
    """一键出口的请求体。**必须在模块级**：理由同上（PEP 563）。"""

    reason: str = ""
    goal: str = ""


class ModeIn(BaseModel):
    mode: str


class TreeIn(BaseModel):
    subject_id: int
    material_ids: list[int] = Field(default_factory=list)
    replace: bool = False
    pages: str | None = None      # 扫描件读哪几页：'12-16' / '1,3,5'，空则取前几页


class RenameIn(BaseModel):
    name: str


class MergeIn(BaseModel):
    into: int


class GateIn(BaseModel):
    strictness: str = "medium"


# ── 应用工厂 ──────────────────────────────────────────────────────────


def create_app(settings: config.Settings | None = None) -> FastAPI:
    settings = settings or config.load_settings(os.environ.get("STARMAP_CONFIG"))
    app = FastAPI(title="学习星图", docs_url="/api/docs", redoc_url=None)
    app.state.settings = settings

    settings.data_dir.mkdir(parents=True, exist_ok=True)
    settings.materials_dir.mkdir(parents=True, exist_ok=True)
    settings.images_dir.mkdir(parents=True, exist_ok=True)

    boot = db.connect(settings.db_path)
    try:
        db.migrate(boot)
        # 配置里有 [seed].subjects 就用它（发行版靠这个换成自己的学科）；
        # 没写就还是原来那两个，测试和历史数据完全不受影响。
        seeds = settings.seed_subjects or [
            {"slug": s, "name": n, "description": d} for s, n, d in SEED_SUBJECTS
        ]
        for item in seeds:
            store.ensure_subject(boot, item["slug"], item["name"], item["description"])
        indexer_svc.reconcile_stale(boot)
        # M1.5-5：超期草稿归档。启动时做一次，不建定时任务（GC19 不排程）。
        expired = cards_svc.expire_drafts(boot, settings)
        if expired:
            print(f"[startup] 归档了 {expired} 张超期草稿", file=sys.stderr)
    finally:
        boot.close()

    app.mount("/static", StaticFiles(directory=str(ROOT / "static")), name="static")

    def get_conn():
        conn = db.connect(settings.db_path)
        try:
            yield conn
        finally:
            conn.close()

    # ── 页面公用上下文 ──────────────────────────────────────────────
    def current_subject(conn, slug: str | None) -> dict:
        if slug:
            subject = store.get_subject(conn, slug)
            if subject:
                return subject
        subjects = store.list_subjects(conn)
        if not subjects:
            raise HTTPException(500, "没有任何学科")
        return subjects[0]

    def page_ctx(request: Request, conn, view: str, subject: dict, **extra: Any) -> dict:
        ctx = {
            "request": request,
            "view": view,
            "subjects": store.list_subjects(conn),
            "subject": subject,
            "stats": store.subject_stats(conn, int(subject["id"])),
            "embed_status": embed.status(settings),
            "card_tier": cards_svc.get_tier(conn),
            "chat_mode": chatmode_svc.get_mode(conn),
            "asset_v": ASSET_VERSION,
            "observation": observe_svc.summary(conn, int(subject["id"])),
        }
        ctx.update(extra)
        return ctx

    # ═══════════════════════════════════════════════════════════════
    # 页面
    # ═══════════════════════════════════════════════════════════════

    # ── 添加到桌面（PWA）：应用清单与 Service Worker ──────────────
    # sw.js 必须挂在根路径（从 /static/sw.js 提供的话 scope 只有 /static/），
    # 所以单独一条路由把它送到浏览器；no-cache 保证改了之后手机上拿得到新版。

    @app.get("/manifest.webmanifest", include_in_schema=False)
    def pwa_manifest():
        return JSONResponse(
            {
                "id": "/",
                "name": "学习星图",
                "short_name": "学习星图",
                "description": "本机学习工具：宏观知识树 + 从聊天里长出来的元知识卡",
                "lang": "zh-CN",
                "start_url": "/chat",
                "scope": "/",
                "display": "standalone",
                "background_color": "#f4f6f7",
                "theme_color": "#0f766e",
                "icons": [
                    {"src": "/static/icons/icon-192.png", "sizes": "192x192", "type": "image/png"},
                    {"src": "/static/icons/icon-512.png", "sizes": "512x512", "type": "image/png"},
                    {
                        "src": "/static/icons/icon-maskable-512.png",
                        "sizes": "512x512",
                        "type": "image/png",
                        "purpose": "maskable",
                    },
                ],
            },
            media_type="application/manifest+json",
        )

    @app.get("/sw.js", include_in_schema=False)
    def service_worker():
        return FileResponse(
            ROOT / "static" / "sw.js",
            media_type="text/javascript",
            headers={"Cache-Control": "no-cache"},
        )

    @app.get("/", include_in_schema=False)
    def index():
        return RedirectResponse("/chat")

    @app.get("/chat", response_class=HTMLResponse)
    def chat_page(
        request: Request,
        subject: str | None = None,
        session_id: int | None = None,
        msg: int | None = None,
        quiz: int | None = None,
        conn=Depends(get_conn),
    ):
        subj = current_subject(conn, subject)
        sessions = store.list_sessions(conn, int(subj["id"]))
        if session_id is None and sessions:
            session_id = int(sessions[0]["id"])
        if session_id is None:
            session_id = store.create_session(conn, int(subj["id"]))
            sessions = store.list_sessions(conn, int(subj["id"]))
        session = store.get_session(conn, session_id)
        if session is None:
            raise HTTPException(404, "会话不存在")
        messages = _enrich(store.list_messages(conn, session_id))
        focus_message_id = None
        if msg is not None:
            anchor = store.one(
                conn,
                "SELECT id FROM message WHERE id = ? AND session_id = ?",
                (msg, session_id),
            )
            if anchor is not None:
                focus_message_id = int(anchor["id"])
        if request.query_params.get("from") == "search":
            observe_svc.record(
                conn,
                "search_open",
                subject_id=int(subj["id"]),
                session_id=session_id,
                message_id=focus_message_id,
                query=request.query_params.get("q") or None,
            )
        session_drafts = store.session_cards(conn, session_id, statuses=("draft",))
        session_active = store.session_cards(conn, session_id, statuses=("active",))
        just_accepted = cards_svc.session_new_cards(conn, session_id)
        return TEMPLATES.TemplateResponse(
            request,
            "chat.html",
            page_ctx(
                request,
                conn,
                "chat",
                subj,
                sessions=sessions,
                session=session,
                messages=messages,
                focus_message_id=focus_message_id,
                drafts=session_drafts,
                session_cards=session_active,
                just_accepted=just_accepted,
                digest_preview=digest_svc.preview(conn, session_id),
                digest_status=digest_svc.status_of(conn, session_id),
                quiz_state=(
                    quiz_svc.get_quiz_state(conn, quiz, session_id=session_id)
                    if quiz is not None else None
                ),
            ),
        )

    @app.get("/tree", response_class=HTMLResponse)
    def tree_page(request: Request, subject: str | None = None, conn=Depends(get_conn)):
        subj = current_subject(conn, subject)
        observe_svc.record(conn, "tree_view", subject_id=int(subj["id"]))
        tree = store.node_tree(conn, int(subj["id"]))
        counts = store.node_card_counts(conn, int(subj["id"]))
        # 「未归类」只在真有卡掉进去时才显示，空的时候别占地方
        tree = [n for n in tree if not (n["kind"] == "inbox" and not counts.get(int(n["id"])))]
        materials = store.list_materials(conn, int(subj["id"]))
        return TEMPLATES.TemplateResponse(
            request,
            "tree.html",
            page_ctx(
                request,
                conn,
                "tree",
                subj,
                tree=tree,
                counts=counts,
                materials=materials,
            ),
        )

    @app.get("/node/{node_id}", response_class=HTMLResponse)
    def node_page(request: Request, node_id: int, conn=Depends(get_conn)):
        node = store.node_by_id(conn, node_id)
        if node is None:
            raise HTTPException(404, "节点不存在")
        observe_svc.record(
            conn, "node_view", subject_id=int(node["subject_id"]), node_id=node_id
        )
        if request.query_params.get("from") == "search":
            observe_svc.record(
                conn,
                "search_open",
                subject_id=int(node["subject_id"]),
                node_id=node_id,
                query=request.query_params.get("q") or None,
            )
        subj = store.get_subject(conn, int(node["subject_id"]))
        return TEMPLATES.TemplateResponse(
            request,
            "node.html",
            page_ctx(
                request,
                conn,
                "tree",
                subj,
                node=node,
                breadcrumb=store.node_ancestors(conn, node_id),
                aliases=store.node_aliases(conn, node_id),
                cards=store.node_cards(conn, node_id, statuses=("active",)),
                drafts=store.node_cards(conn, node_id, statuses=("draft",)),
                children=store.node_children(conn, node_id, int(node["subject_id"])),
            ),
        )

    @app.get("/theme/{theme_id}", response_class=HTMLResponse)
    def theme_page(request: Request, theme_id: int, conn=Depends(get_conn)):
        theme = store.one(conn, "SELECT * FROM card_theme WHERE id = ?", (theme_id,))
        if theme is None:
            raise HTTPException(404, "主题不存在")
        subject_id = int(theme["subject_id"])
        subj = store.get_subject(conn, subject_id)
        observe_svc.record(conn, "theme_view", subject_id=subject_id)
        return TEMPLATES.TemplateResponse(
            request,
            "theme.html",
            page_ctx(
                request,
                conn,
                "cards",
                subj,
                theme=theme,
                cards=themes_svc.theme_cards(conn, theme_id),
            ),
        )

    @app.get("/collections", response_class=HTMLResponse)
    def themes_page(request: Request, subject: str | None = None, conn=Depends(get_conn)):
        subj = current_subject(conn, subject)
        observe_svc.record(conn, "cards_view", subject_id=int(subj["id"]))
        return TEMPLATES.TemplateResponse(
            request,
            "themes.html",
            page_ctx(
                request,
                conn,
                "cards",
                subj,
                themes=themes_svc.list_themes(conn, int(subj["id"])),
                orphans=themes_svc.orphan_cards(conn, int(subj["id"])),
            ),
        )

    @app.get("/cards", response_class=HTMLResponse)
    def cards_page(
        request: Request,
        subject: str | None = None,
        status: str = "",
        q: str | None = None,
        view: str = "",
        days: int = 0,
        conn=Depends(get_conn),
    ):
        subj = current_subject(conn, subject)
        if not status and not q and not view:
            observe_svc.record(conn, "cards_view", subject_id=int(subj["id"]))
            return TEMPLATES.TemplateResponse(
                request,
                "themes.html",
                page_ctx(
                    request,
                    conn,
                    "cards",
                    subj,
                    themes=themes_svc.list_themes(conn, int(subj["id"])),
                    orphans=themes_svc.orphan_cards(conn, int(subj["id"])),
                ),
            )
        observe_svc.record(conn, "cards_view", subject_id=int(subj["id"]))
        status_map = {
            "active": ("active",),
            "draft": ("draft",),
            "deprecated": ("deprecated",),
            "all": ("active", "draft", "deprecated"),
        }
        # 显式 status/q/view 走平铺、搜索或休眠入口；缺省请求已由上方早退分支返回主题页。
        resolved = status or "active"
        statuses = status_map.get(resolved, ("active",))
        dormant = view == "dormant"
        sleep_days = days if days > 0 else cards_svc.DORMANT_DAYS
        if dormant:
            cards = cards_svc.dormant_cards(conn, int(subj["id"]), days=sleep_days)
        elif q:
            cards = search_svc.search_cards(
                conn, settings, q, subject_id=int(subj["id"]), statuses=statuses
            )
        else:
            cards = store.list_cards(conn, subject_id=int(subj["id"]), statuses=statuses)
        return TEMPLATES.TemplateResponse(
            request,
            "cards.html",
            page_ctx(
                request,
                conn,
                "cards",
                subj,
                cards=cards,
                status=resolved,
                q=q or "",
                # 偏差（brief Step 5 用 view=）：page_ctx 第三个形参已叫 view（导航高亮用），
                # 再传 view= 会 TypeError；改传布尔 dormant，模板同名判断。
                dormant=dormant,
                days=sleep_days,
                mode=digest_svc.get_mode(conn),
            ),
        )

    @app.get("/session/{session_id}/digest", response_class=HTMLResponse)
    def session_digest_page(request: Request, session_id: int, conn=Depends(get_conn)):
        session = store.get_session(conn, session_id)
        if session is None:
            raise HTTPException(404, "会话不存在")
        subject_id = session.get("subject_id")
        subj = store.get_subject(conn, int(subject_id)) if subject_id else current_subject(conn, None)
        observe_svc.record(
            conn, "digest_view", subject_id=int(subj["id"]), session_id=session_id
        )
        if store.one(conn, "SELECT id FROM session_digest WHERE session_id = ?", (session_id,)) is None:
            digest_svc.generate(conn, settings, session_id)
        return TEMPLATES.TemplateResponse(
            request,
            "session_digest.html",
            page_ctx(
                request,
                conn,
                "chat",
                subj,
                session=session,
                digest=digest_svc.get(conn, session_id),
                items=digest_svc.items_with_cards(conn, session_id),
                mode=digest_svc.get_mode(conn),
            ),
        )

    @app.get("/card/{card_id}", response_class=HTMLResponse)
    def card_page(request: Request, card_id: int, conn=Depends(get_conn)):
        card = cards_svc.card_with_nodes(conn, card_id)
        if card is None:
            raise HTTPException(404, "卡片不存在")
        subj = store.get_subject(conn, int(card["subject_id"])) if card.get("subject_id") else current_subject(conn, None)
        observe_svc.record(
            conn, "card_view", subject_id=int(subj["id"]), card_id=card_id
        )
        if request.query_params.get("from") == "search":
            observe_svc.record(
                conn,
                "search_open",
                subject_id=int(subj["id"]),
                card_id=card_id,
                query=request.query_params.get("q") or None,
            )
        session = store.get_session(conn, int(card["session_id"])) if card.get("session_id") else None
        return TEMPLATES.TemplateResponse(
            request,
            "card.html",
            page_ctx(
                request,
                conn,
                "cards",
                subj,
                card=card,
                session=session,
                signal_label=SIGNAL_LABELS.get(card.get("signal") or "", ""),
            ),
        )

    @app.get("/materials", response_class=HTMLResponse)
    def materials_page(request: Request, subject: str | None = None, conn=Depends(get_conn)):
        subj = current_subject(conn, subject)
        return TEMPLATES.TemplateResponse(
            request,
            "materials.html",
            page_ctx(
                request,
                conn,
                "materials",
                subj,
                materials=store.list_materials(conn, int(subj["id"])),
                embed_progress=indexer_svc.get_progress(conn),
            ),
        )

    @app.get("/search", response_class=HTMLResponse)
    def search_page(request: Request, q: str = "", subject: str | None = None, conn=Depends(get_conn)):
        subj = current_subject(conn, subject)
        if q.strip():
            observe_svc.record(conn, "search", subject_id=int(subj["id"]), query=q.strip())
        result = (
            search_svc.search_all(conn, settings, q, subject_id=int(subj["id"]))
            if q
            else {"cards": [], "nodes": [], "messages": []}
        )
        return TEMPLATES.TemplateResponse(
            request,
            "search.html",
            page_ctx(request, conn, "search", subj, q=q, result=result),
        )

    # ═══════════════════════════════════════════════════════════════
    # JSON API
    # ═══════════════════════════════════════════════════════════════

    @app.post("/api/themes/{theme_id}/rename")
    def api_rename_theme(theme_id: int, payload: RenameIn, conn=Depends(get_conn)):
        try:
            theme = themes_svc.rename(conn, theme_id, payload.name)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        if theme is None:
            raise HTTPException(404, "主题不存在")
        return {"ok": True, "theme": theme}

    @app.post("/api/themes/{theme_id}/merge")
    def api_merge_theme(theme_id: int, payload: MergeIn, conn=Depends(get_conn)):
        try:
            theme = themes_svc.merge(conn, theme_id, payload.into)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        if theme is None:
            raise HTTPException(404, "主题不存在")
        return {"ok": True, "theme": theme}

    @app.post("/api/themes/{theme_id}/archive")
    def api_archive_theme(theme_id: int, conn=Depends(get_conn)):
        theme = themes_svc.archive(conn, theme_id)
        if theme is None:
            raise HTTPException(404, "主题不存在")
        return {"ok": True, "theme": theme}

    @app.get("/api/health")
    def api_health(conn=Depends(get_conn)):
        return {
            "ok": True,
            "config_sources": [str(p) for p in settings.sources],
            "db": str(settings.db_path),
            "embed": embed.status(settings),
            "subjects": store.list_subjects(conn),
        }

    @app.post("/api/sessions")
    def api_create_session(payload: SessionIn, conn=Depends(get_conn)):
        subject_id = payload.subject_id
        if subject_id is None:
            subjects = store.list_subjects(conn)
            if not subjects:
                raise HTTPException(400, "没有学科")
            subject_id = int(subjects[0]["id"])
        session_id = store.create_session(conn, subject_id, title=payload.title)
        return {"session_id": session_id}

    @app.post("/api/chat/{session_id}/turn")
    def api_turn(
        session_id: int,
        payload: TurnIn,
        background: BackgroundTasks,
        conn=Depends(get_conn),
    ):
        if not payload.text.strip() and not payload.image_paths:
            raise HTTPException(400, "空的输入")
        try:
            result = chat_svc.send_turn(
                conn,
                settings,
                session_id,
                payload.text.strip(),
                image_paths=payload.image_paths or None,
                mode=payload.mode,
            )
        except Exception as exc:
            raise HTTPException(502, f"模型调用失败：{exc}") from exc

        response: dict[str, Any] = {"ok": True, **result}
        if payload.extract:
            # 抽卡丢到后台：用户先看到答案，卡晚几秒出现在右栏
            background.add_task(_run_extraction, settings, session_id)
            response["extraction"] = "pending"
        return response

    @app.get("/api/sessions/{session_id}/cards")
    def api_session_cards(session_id: int, conn=Depends(get_conn)):
        return {
            "drafts": store.session_cards(conn, session_id, statuses=("draft",)),
            "active": store.session_cards(conn, session_id, statuses=("active",)),
            "new": cards_svc.session_new_cards(conn, session_id),
        }

    @app.post("/api/sessions/{session_id}/extract")
    def api_extract(session_id: int, force: bool = False, conn=Depends(get_conn)):
        try:
            return cards_svc.extract_from_turn(conn, settings, session_id, force=force)
        except Exception as exc:
            raise HTTPException(502, f"抽卡失败：{exc}") from exc

    @app.post("/api/sessions/{session_id}/digest")
    def api_build_digest(session_id: int, conn=Depends(get_conn)):
        try:
            result = digest_svc.generate(conn, settings, session_id)
        except ValueError as exc:
            raise HTTPException(404, str(exc)) from exc
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(502, f"收据生成失败：{exc}") from exc
        total = sum(len(item["card_ids"]) for item in result["items"])
        return {"ok": True, **result, "cards": total}

    @app.get("/api/sessions/{session_id}/digest")
    def api_get_digest(session_id: int, conn=Depends(get_conn)):
        return {"ok": True, "digest": digest_svc.get(conn, session_id)}

    # ── 本场学习记录（M1.6-10）：预览 → 确认 → 保存两道门 ──────────
    # 与上面 digest 的三条**并存**：digest 是「本场收据」的 3–5 条线索，
    # receipt 是五段学习记录。两条路互不调用、互不改写对方的状态。

    @app.post("/api/sessions/{session_id}/receipt")
    def api_build_receipt(session_id: int, conn=Depends(get_conn)):
        try:
            return receipt_svc.build(conn, settings, session_id)
        except receipt_svc.ReceiptTooLarge as exc:
            # 超上限是**错误**，不是「少给几张」：413 让前端能明确说「去归档几张卡」。
            raise HTTPException(413, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(404, str(exc)) from exc
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(502, f"收据生成失败：{exc}") from exc

    @app.post("/api/sessions/{session_id}/receipt/confirm")
    def api_confirm_receipt(session_id: int, conn=Depends(get_conn)):
        try:
            return receipt_svc.confirm(conn, session_id)
        except ValueError as exc:
            # 「还没有预览」/「已经保存过」都是用户可纠正的前置条件，不是 404。
            raise HTTPException(400, str(exc)) from exc

    @app.get("/api/sessions/{session_id}/receipt")
    def api_get_receipt(session_id: int, conn=Depends(get_conn)):
        row = receipt_svc.get(conn, session_id)
        if row is None:
            raise HTTPException(404, "还没有学习记录")
        return row

    @app.get("/session/{session_id}/receipt", response_class=HTMLResponse)
    def page_receipt(request: Request, session_id: int, conn=Depends(get_conn)):
        session = store.get_session(conn, session_id)
        if session is None:
            raise HTTPException(404, "会话不存在")
        # 偏差（brief 写 `current_subject(conn, None if session is None else None)`）：
        # 那个三元是恒等式，且会话属于 python 学科时会显示 math 的导航/「回到聊天」链接。
        # 按相邻的 digest 页同一写法取会话自己的学科。
        subject_id = session.get("subject_id")
        subj = store.get_subject(conn, int(subject_id)) if subject_id else current_subject(conn, None)
        receipt = receipt_svc.get(conn, session_id)
        return TEMPLATES.TemplateResponse(
            request,
            "receipt.html",
            page_ctx(
                request,
                conn,
                "chat",           # 导航高亮：receipt 没有自己的标签页，跟 digest 页一致归到聊天
                subj,
                session=session,
                receipt=receipt,
            ),
        )

    @app.post("/api/cards/{card_id}/confirm")
    def api_confirm_card(card_id: int, conn=Depends(get_conn)):
        card = cards_svc.confirm_card(conn, settings, card_id)
        if card is None:
            raise HTTPException(404, "卡片不存在")
        return {"ok": True, "card": card}

    @app.post("/api/cards/{card_id}/undo")
    def api_undo_card(card_id: int, conn=Depends(get_conn)):
        result = cards_svc.undo_accept(conn, settings, card_id)
        if result is None:
            raise HTTPException(404, "卡片不存在或时间戳无法解析")
        if result.get("error") == "expired":
            raise HTTPException(400, "超过 24 小时，不能再撤回")
        if result.get("error"):
            raise HTTPException(400, "这张卡不在撤回窗口里")
        return {"ok": True, "card": result}

    @app.post("/api/cards/{card_id}/archive")
    def api_archive_card(card_id: int, conn=Depends(get_conn)):
        card = cards_svc.archive_card(conn, settings, card_id)
        if card is None:
            raise HTTPException(404, "卡片不存在")
        return {"ok": True, "card": card}

    @app.post("/api/cards/{card_id}/restore")
    def api_restore_card(card_id: int, conn=Depends(get_conn)):
        card = cards_svc.restore_card(conn, settings, card_id)
        if card is None:
            raise HTTPException(404, "卡片不存在")
        return {"ok": True, "card": card}

    @app.post("/api/cards/undo-accepted")
    def api_undo_accepted(
        subject_id: int | None = None,
        session_id: int | None = None,
        conn=Depends(get_conn),
    ):
        sql = (
            "SELECT id FROM card WHERE status = 'active' AND accepted_by = 'auto' "
            "AND accepted_at IS NOT NULL AND accepted_at > ?"
        )
        params: list[Any] = [db.utcnow_offset(-cards_svc.ACCEPT_WINDOW_HOURS)]
        if subject_id is not None:
            sql += " AND subject_id = ?"
            params.append(subject_id)
        if session_id is not None:
            sql += " AND session_id = ?"
            params.append(session_id)
        ids = [int(row["id"]) for row in store.rows(conn, sql, params)]
        undone = 0
        for card_id in ids:
            result = cards_svc.undo_accept(conn, settings, card_id)
            if result is not None and not result.get("error"):
                undone += 1
        return {"ok": True, "undone": undone}

    @app.post("/api/capture")
    def api_capture(payload: CaptureIn, conn=Depends(get_conn)):
        """手动划重点兜底：用户自己圈出来的那段，按卡处理。"""
        excerpt = payload.text.strip()
        try:
            image_parts = _capture_image_parts(settings, payload.images)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        if not excerpt and not image_parts:
            raise HTTPException(400, "没有划到任何内容")

        anchor = payload.message_id
        row = None
        if anchor:
            row = store.one(conn, "SELECT id FROM message WHERE id = ? AND session_id = ?", (anchor, payload.session_id))
        if row is None:
            last = store.one(
                conn,
                "SELECT id FROM message WHERE session_id = ? ORDER BY id DESC LIMIT 1",
                (payload.session_id,),
            )
            anchor = int(last["id"]) if last else None

        NL = chr(10)
        if excerpt:
            transcript = "【用户自己在对话里划出的重点，请据此抽卡】" + NL + excerpt
        else:
            transcript = "【用户自己在对话里划出的重点只有图片，请看图抽卡】"
        if payload.note.strip():
            transcript += NL + NL + "【用户补充说明】" + NL + payload.note.strip()

        try:
            return cards_svc.extract_from_turn(
                conn,
                settings,
                payload.session_id,
                messages=[{"id": anchor or 0, "role": "user", "content": transcript}],
                force=True,
                skip_value_filter=True,   # 用户亲手划的，价值判断已经做过了
                manual=True,
                image_parts=image_parts or None,
            )
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(502, f"抽卡失败：{exc}") from exc

    @app.get("/api/config/tutor")
    def api_get_tutor(conn=Depends(get_conn)):
        cfg, errors = tutor_svc.load_config(conn)
        return {
            "enabled": cfg.enabled,
            "failure_threshold": cfg.failure_threshold,
            "research_per_step": cfg.research_per_step,
            "state_budget": cfg.state_budget,
            "invalid_keys": errors,   # GC28：非法配置必须让页面看得见
        }

    @app.post("/api/config/tutor")
    def api_set_tutor(payload: TutorIn, conn=Depends(get_conn)):
        return {"enabled": tutor_svc.set_enabled(conn, payload.enabled)}

    @app.get("/api/config/chat_mode")
    def api_get_chat_mode(conn=Depends(get_conn)):
        return {"mode": chatmode_svc.get_mode(conn), "modes": list(chatmode_svc.MODES)}

    @app.post("/api/config/chat_mode")
    def api_set_chat_mode(payload: ChatModeIn, conn=Depends(get_conn)):
        try:
            return {"mode": chatmode_svc.set_mode(conn, payload.mode)}
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    # ── 闸门（M2-4）：两个按钮 + 档位配置 ──────────────────────────────
    # 「先试一步」那条消息上的两个按钮打到这里。**不经过模型**：证据落库与
    # 卡片正文都靠确定性代码。

    @app.post("/api/gate/{log_id}/attempt")
    def api_gate_attempt(log_id: int, conn=Depends(get_conn)):
        """用户点「我想出来了」。写 gate_attempt(grade=1)，幂等。"""
        row = store.one(conn, "SELECT session_id FROM gate_log WHERE id = ?", (log_id,))
        if row is None or row.get("session_id") is None:
            raise HTTPException(404, "闸门记录不存在")
        try:
            result = gate_svc.apply_attempt(conn, log_id, session_id=int(row["session_id"]))
        except ValueError as exc:
            raise HTTPException(404, str(exc)) from exc
        # 写一条 assistant 消息把闸门消息「挤下去」，否则冷却会让下一问永远放行
        session_id = int(row["session_id"])
        message = store.add_message(
            conn, session_id, "assistant", "好。那你继续问 —— 我不打断了。", model=None,
        )
        indexer_svc.index_message(conn, settings, message)
        return {**result, "message_id": int(message["id"])}

    @app.post("/api/gate/{log_id}/open")
    def api_gate_open(log_id: int, conn=Depends(get_conn)):
        """用户点「直接看卡」。写 gate_open(grade=NULL)，返回卡片正文。"""
        row = store.one(conn, "SELECT session_id FROM gate_log WHERE id = ?", (log_id,))
        if row is None or row.get("session_id") is None:
            raise HTTPException(404, "闸门记录不存在")
        session_id = int(row["session_id"])
        try:
            card = gate_svc.apply_open(conn, log_id, session_id=session_id)
        except ValueError as exc:
            raise HTTPException(404, str(exc)) from exc
        if card is None:
            raise HTTPException(404, "卡片已不可用")
        rendered = gate_svc.render_card(card)
        message = store.add_message(
            conn, session_id, "assistant",
            _gate_card_text(rendered),
            model=None,
            meta={"gate_card": {"log_id": log_id, "card_id": rendered["id"]}},
        )
        indexer_svc.index_message(conn, settings, message)   # 卡片正文有检索价值
        return {"ok": True, "message_id": int(message["id"]), "card": rendered}

    @app.get("/api/config/gate")
    def api_get_gate(conn=Depends(get_conn)):
        cfg, errors = gate_svc.load_config(conn)
        return {
            "strictness": cfg.strictness,
            "node_cover": cfg.node_cover,
            "idf_floor": cfg.idf_floor,
            "invalid_keys": errors,
        }

    @app.post("/api/config/gate")
    def api_set_gate(payload: GateIn, conn=Depends(get_conn)):
        value = (payload.strictness or "").strip().lower()
        if value not in gate_svc.STRICTNESS_LEVELS:
            raise HTTPException(400, f"未知档位：{value}")
        store.set_config(conn, gate_svc.KEY_STRICTNESS, value)
        cfg, errors = gate_svc.load_config(conn)
        return {"strictness": cfg.strictness, "node_cover": cfg.node_cover,
                "idf_floor": cfg.idf_floor, "invalid_keys": errors}

    # ── 测验（M3）：入口在聊天页，但**不写 message 表**（GC43）────────
    @app.post("/api/quiz/create")
    def api_quiz_create(payload: QuizCreateIn, conn=Depends(get_conn)):
        # 非法题量是**请求错误**（400），不是上游失败（502）——别让他以为模型挂了。
        # （审计发现的矛盾：generate 抛 QuizError、路由统一映射 502，但测试期望 400。）
        if payload.n not in quiz_svc.QUIZ_SIZES:
            raise HTTPException(400, f"题量只能是 {'/'.join(map(str, quiz_svc.QUIZ_SIZES))}")
        subject_id = payload.subject_id
        if subject_id is None:
            subjects = store.list_subjects(conn)
            if not subjects:
                raise HTTPException(500, "没有任何学科")
            subject_id = int(subjects[0]["id"])
        # 优先挂到页面当前所在的会话（前端会传）。只有没传或该会话不属于本学科时，
        # 才回落到「最新会话 / 新建」——否则在旧会话里点测验，面板会因为越权检查而
        # 静默不渲染（controller 取证：startQuiz 原样只发 subject_id + n）。
        session_id = payload.session_id
        if session_id is not None:
            owned = store.one(
                conn, "SELECT id FROM session WHERE id = ? AND subject_id = ?",
                (int(session_id), subject_id),
            )
            if owned is None:
                session_id = None
        if session_id is None:
            sessions = store.list_sessions(conn, subject_id)
            session_id = int(sessions[0]["id"]) if sessions else store.create_session(conn, subject_id)
        try:
            return {"ok": True, **quiz_svc.generate(
                conn, settings, subject_id=subject_id, session_id=session_id,
                n=payload.n, request_text=payload.request_text.strip(),
            )}
        except quiz_svc.QuizError as exc:
            raise HTTPException(502, f"{exc} 再点一次，或者先去聊两句。") from exc
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(502, f"出题失败：{exc}。再点一次。") from exc

    @app.get("/api/quiz/{quiz_id}")
    def api_quiz_get(quiz_id: int, conn=Depends(get_conn)):
        state = quiz_svc.get_quiz_state(conn, quiz_id)
        if state is None:
            raise HTTPException(404, "测验不存在")
        return {"ok": True, **state}

    @app.post("/api/quiz/{quiz_id}/items/{item_id}/answer")
    def api_quiz_answer(quiz_id: int, item_id: int, payload: QuizAnswerIn,
                        conn=Depends(get_conn)):
        # 空答案是**请求错误**（400）；先在这里拦，别让它掉进 judge_item 之后
        # 与「模型判分失败」共用 502——那会让人以为上游挂了。
        if not payload.text.strip() and not payload.image_paths:
            raise HTTPException(400, "答案还是空的")
        # 题目不存在是 404，同样在调用之前判：judge_item 抛的 QuizError
        # 语义上是「上游没给出可用结果」，不该混进来。
        row = store.one(conn, "SELECT id FROM quiz_item WHERE id = ? AND quiz_id = ?",
                        (item_id, quiz_id))
        if row is None:
            raise HTTPException(404, "这道题不在本份测验里")
        try:
            return {"ok": True, **quiz_svc.judge_item(
                conn, settings, quiz_id=quiz_id, item_id=item_id,
                answer_text=payload.text.strip(),
                image_paths=payload.image_paths or None,
            )}
        except quiz_svc.QuizError as exc:
            raise HTTPException(502, f"{exc} 再点一次。") from exc

    @app.post("/api/quiz/{quiz_id}/items/{item_id}/dispute")
    def api_quiz_dispute(quiz_id: int, item_id: int, conn=Depends(get_conn)):
        row = store.one(conn, "SELECT id FROM quiz_item WHERE id = ? AND quiz_id = ?",
                        (item_id, quiz_id))
        if row is None:
            raise HTTPException(404, "这道题不在本份测验里")
        try:
            return {"ok": True, **quiz_svc.dispute_item(conn, quiz_id, item_id)}
        except quiz_svc.QuizError as exc:
            # 「还没判分」是用户可纠正的前置条件，不是上游故障。
            raise HTTPException(400, str(exc)) from exc

    @app.post("/api/quiz/{quiz_id}/items/{item_id}/undispute")
    def api_quiz_undispute(quiz_id: int, item_id: int, conn=Depends(get_conn)):
        row = store.one(conn, "SELECT id FROM quiz_item WHERE id = ? AND quiz_id = ?",
                        (item_id, quiz_id))
        if row is None:
            raise HTTPException(404, "这道题不在本份测验里")
        try:
            return {"ok": True, **quiz_svc.undispute_item(conn, quiz_id, item_id)}
        except quiz_svc.QuizError as exc:
            raise HTTPException(400, str(exc)) from exc

    # ── 强制出口一键直达（spec §6.7.6）：**不经过模型**，直接驱动状态机 ──
    @app.post("/api/chat/{session_id}/tutor/{action}")
    def api_tutor_escape(session_id: int, action: str, payload: EscapeIn, conn=Depends(get_conn)):
        try:
            return chat_svc.user_escape(
                conn, settings, session_id, action,
                reason=payload.reason, goal=payload.goal,
            )
        except tutor_svc.EscapeError as exc:
            raise HTTPException(400, str(exc)) from exc
        except ValueError as exc:
            # 会话不存在 / 引导没开：不是「请求写错了」，是「这条链不存在」。
            raise HTTPException(404, str(exc)) from exc

    @app.get("/api/chat/{session_id}/tutor")
    def api_tutor_state(session_id: int, conn=Depends(get_conn)):
        """这一场当前的出口该不该显示。**服务端说了算**，前端不自己算阈值。"""
        cfg, errors = tutor_svc.load_config(conn)
        if not cfg.enabled:
            return {"enabled": False, "phase": None, "show_escape": False,
                    "fails": 0, "threshold": cfg.failure_threshold, "invalid_keys": errors}
        state = tutor_svc.fold(conn, session_id)
        fails = state.fail_count()
        return {
            "enabled": True,
            "phase": state.phase,
            "goal": state.goal,
            "step": state.current + 1,
            "total": state.total,
            "fails": fails,
            "threshold": cfg.failure_threshold,
            "show_escape": state.phase in ("WAIT_FEEDBACK", "DEGRADED"),
            "at_threshold": fails >= cfg.failure_threshold,
            "paused": state.phase == "PAUSED",
            "invalid_keys": errors,
        }

    @app.get("/api/config/card_tier")
    def api_get_tier(conn=Depends(get_conn)):
        return {"tier": cards_svc.get_tier(conn)}

    @app.post("/api/config/card_tier")
    def api_set_tier(payload: TierIn, conn=Depends(get_conn)):
        try:
            return {"tier": cards_svc.set_tier(conn, payload.tier)}
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.get("/api/config/card_mode")
    def api_get_mode(conn=Depends(get_conn)):
        return {"mode": digest_svc.get_mode(conn)}

    @app.post("/api/config/card_mode")
    def api_set_mode(payload: ModeIn, conn=Depends(get_conn)):
        try:
            return {"mode": digest_svc.set_mode(conn, payload.mode)}
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.post("/api/cards/confirm-drafts")
    def api_confirm_drafts(
        subject_id: int | None = None,
        session_id: int | None = None,
        conn=Depends(get_conn),
    ):
        sql = "SELECT id FROM card WHERE status = 'draft'"
        params: list[Any] = []
        if subject_id is not None:
            sql += " AND subject_id = ?"
            params.append(subject_id)
        if session_id is not None:
            sql += " AND session_id = ?"
            params.append(session_id)
        ids = [int(row["id"]) for row in store.rows(conn, sql, params)]
        for card_id in ids:
            cards_svc.confirm_card(conn, settings, card_id)
        return {"ok": True, "confirmed": len(ids)}

    @app.post("/api/cards/discard-drafts")
    def api_discard_drafts(
        subject_id: int | None = None,
        session_id: int | None = None,
        conn=Depends(get_conn),
    ):
        """批量「丢弃」= 归档：可搜索、可复活，不是物理删除。"""
        sql = "UPDATE card SET status = 'deprecated', updated_at = ? WHERE status = 'draft'"
        params: list[Any] = [db.utcnow()]
        if subject_id is not None:
            sql += " AND subject_id = ?"
            params.append(subject_id)
        if session_id is not None:
            sql += " AND session_id = ?"
            params.append(session_id)
        with conn:
            cur = conn.execute(sql, params)
        return {"ok": True, "discarded": cur.rowcount}

    @app.post("/api/cards/{card_id}/discard")
    def api_discard_card(card_id: int, conn=Depends(get_conn)):
        """旧名保留：语义已改为「归档」（Archive 而非 Delete）。"""
        card = cards_svc.archive_card(conn, settings, card_id)
        if card is None:
            raise HTTPException(404, "卡片不存在")
        return {"ok": True}

    @app.post("/api/materials")
    def api_upload(
        file: UploadFile = File(...),
        subject_id: int = Form(...),
        kind: str = Form("other"),
        title: str = Form(""),
        conn=Depends(get_conn),
    ):
        data = file.file.read()
        if not data:
            raise HTTPException(400, "空文件")
        material = materials_svc.save_material(
            conn,
            settings,
            subject_id,
            file.filename or "upload.bin",
            data,
            kind=kind,
            title=title or None,
            mime=file.content_type,
        )
        return {"ok": True, "material": material}

    @app.post("/api/embed/reindex")
    def api_embed_reindex(
        background: BackgroundTasks,
        subject_id: int | None = None,
        conn=Depends(get_conn),
    ):
        state = indexer_svc.get_progress(conn)
        if state.get("status") in ("queued", "running"):
            return {"ok": True, "started": False, "reason": "已有索引任务在进行"}
        indexer_svc.set_progress(
            conn, {"status": "queued", "done": 0, "failed": 0, "total": None}
        )

        def _run() -> None:
            bg_conn = db.connect(settings.db_path)
            try:
                indexer_svc.reindex_all(bg_conn, settings, subject_id)
            except Exception as exc:  # noqa: BLE001 —— 后台任务不能把异常吞成静默失败
                indexer_svc.set_progress(
                    bg_conn,
                    {
                        "status": "error",
                        "error": str(exc)[:500],
                        "done": 0,
                        "failed": 0,
                        "total": None,
                        "finished_at": db.utcnow(),
                    },
                )
            finally:
                bg_conn.close()

        background.add_task(_run)
        return {"ok": True, "started": True}

    @app.get("/api/embed/reindex")
    def api_embed_reindex_status(conn=Depends(get_conn)):
        return indexer_svc.get_progress(conn)

    @app.post("/api/chat/{session_id}/stream")
    def api_stream(session_id: int, payload: TurnIn):
        if not payload.text.strip() and not payload.image_paths:
            raise HTTPException(400, "空的输入")

        def event_stream():
            conn = db.connect(settings.db_path)
            try:
                for event in chat_svc.stream_turn(
                    conn, settings, session_id, payload.text.strip(),
                    image_paths=payload.image_paths or None,
                    mode=payload.mode,
                ):
                    yield "data: " + json.dumps(event, ensure_ascii=False) + "\n\n"
                yield "data: " + json.dumps({"type": "end"}, ensure_ascii=False) + "\n\n"
            except Exception as exc:  # noqa: BLE001
                yield "data: " + json.dumps(
                    {"type": "error", "message": str(exc)[:500]}, ensure_ascii=False
                ) + "\n\n"
            finally:
                conn.close()

        return StreamingResponse(
            event_stream(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @app.get("/media/{name}")
    def media(name: str):
        safe = Path(name).name
        path = (settings.images_dir / safe).resolve()
        try:
            path.relative_to(settings.images_dir.resolve())
        except ValueError:
            raise HTTPException(404, "找不到")
        if not path.is_file():
            raise HTTPException(404, "找不到")
        return FileResponse(path)

    @app.post("/api/images")
    def api_upload_image(file: UploadFile = File(...)):
        data = file.file.read()
        if not data:
            raise HTTPException(400, "空文件")
        if len(data) > 25 * 1024 * 1024:
            raise HTTPException(413, "图片太大（上限 25MB）")
        suffix = Path(file.filename or "").suffix.lower()
        if suffix not in (".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"):
            suffix = ".png"
        name = f"{uuid.uuid4().hex}{suffix}"
        (settings.images_dir / name).write_bytes(data)
        return {"ok": True, "path": str(settings.images_dir / name), "name": name}

    @app.post("/api/tree/build")
    def api_build_tree(payload: TreeIn, conn=Depends(get_conn)):
        try:
            return tree_svc.build_tree(
                conn,
                settings,
                payload.subject_id,
                payload.material_ids,
                replace=payload.replace,
                pages=payload.pages,
            )
        except ValueError as exc:
            raise HTTPException(400, f"生成树失败：{exc}") from exc
        except Exception as exc:
            raise HTTPException(502, f"生成树失败：{exc}") from exc

    @app.post("/api/nodes")
    def api_add_node(payload: NodeIn, conn=Depends(get_conn)):
        """手动加子节点：压平后想补细时的出口（spec §6.5）。"""
        title = payload.title.strip()
        if not title:
            raise HTTPException(400, "标题不能为空")
        parent = store.node_by_id(conn, payload.parent_id)
        if parent is None or int(parent["subject_id"]) != int(payload.subject_id):
            raise HTTPException(404, "父节点不存在")
        if str(parent["status"]) != "active" or str(parent["kind"]) == "inbox":
            raise HTTPException(400, "这个节点下面不能加子节点")
        child_kind = {"chapter": "section", "section": "leaf"}.get(str(parent["kind"]))
        if child_kind is None:
            raise HTTPException(400, "最多三层：叶子下面不再加子节点")
        with conn:
            node_id = store.insert_node(
                conn,
                int(payload.subject_id),
                title,
                parent_id=int(parent["id"]),
                kind=child_kind,
                summary=(payload.summary or "").strip() or None,
                origin="manual",
            )
            store.add_alias(conn, node_id, title)
        return {"ok": True, "node": store.node_by_id(conn, node_id)}

    @app.get("/api/tree/{subject_id}")
    def api_tree(subject_id: int, conn=Depends(get_conn)):
        return tree_svc.tree_payload(conn, subject_id)

    @app.get("/api/search")
    def api_search(q: str, subject_id: int | None = None, conn=Depends(get_conn)):
        return search_svc.search_all(conn, settings, q, subject_id=subject_id)

    @app.get("/api/cards/{card_id}")
    def api_card(card_id: int, conn=Depends(get_conn)):
        card = cards_svc.card_with_nodes(conn, card_id)
        if card is None:
            raise HTTPException(404, "卡片不存在")
        return card

    return app
