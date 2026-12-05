"""Streamlit 界面：输入城市 / 天数 / 日期，输出 Markdown 行程表。"""
from __future__ import annotations

import asyncio
import sys
from datetime import date
from pathlib import Path

import streamlit as st

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.config import get_settings  # noqa: E402
from travel_agent.graph import graph_with_session  # noqa: E402

NODE_LABELS = {
    "parse_input": "城市定位",
    "fetch_weather": "天气实况",
    "search_pois": "景点检索",
    "prune_candidates": "候选精简",
    "select_attractions": "LLM 编排",
    "find_restaurants": "周边餐厅",
    "compute_routes": "路径规划",
    "render_markdown": "生成行程表",
    "validate_output": "结果校验",
    "handle_error": "降级处理",
}


def _clear_result() -> None:
    """输入发生变化时清除上次生成的行程，避免界面残留历史内容。"""
    st.session_state["markdown"] = ""
    st.session_state["result_errors"] = []


def run() -> None:
    st.set_page_config(page_title="高德行程规划 Agent", page_icon="🧭", layout="wide")
    st.title("高德行程规划 Agent")
    st.caption(
        "输入目的地城市、出行天数和出发日期，生成按天组织的 Markdown 行程表；"
    )

    settings = get_settings()
    if not settings.has_amap or not settings.has_llm:
        st.error(
            "尚未配置密钥。请在项目根目录创建 `.env`（可参考 `.env.example`），"
            "填入 `AMAP_API_KEY` 与 `LLM_BASE_URL` / `LLM_API_KEY` / `LLM_MODEL` 后重启页面。"
        )
        st.stop()

    today = date.today()
    if "city" not in st.session_state:
        st.session_state["city"] = "北京"
    if "days" not in st.session_state:
        st.session_state["days"] = 3
    stored_date = st.session_state.get("start_date")
    if not isinstance(stored_date, date) or stored_date < today:
        st.session_state["start_date"] = today

    # 不用 st.form：每个输入变化时立即回调清除旧结果，避免第二次输入时残留上次行程。
    col1, col2, col3 = st.columns([3, 1, 2])
    with col1:
        city = st.text_input("目的地城市", key="city", on_change=_clear_result)
    with col2:
        days = st.number_input(
            "出行天数", min_value=1, max_value=10, key="days", on_change=_clear_result
        )
    with col3:
        start_date = st.date_input(
            "出发日期", min_value=today, key="start_date", on_change=_clear_result
        )
    submitted = st.button("生成行程", type="primary", use_container_width=True)

    if not submitted:
        if st.session_state.get("markdown"):
            st.markdown(st.session_state["markdown"], unsafe_allow_html=False)
        if st.session_state.get("result_errors"):
            st.warning("部分数据获取失败：" + "；".join(st.session_state["result_errors"][:4]))
        return

    # 新一轮生成开始，先清空上一轮的展示内容（生成失败时也不残留）。
    st.session_state["markdown"] = ""
    st.session_state["result_errors"] = []
    init_state = {
        "city": city.strip(),
        "days": int(days),
        "start_date": start_date.isoformat(),
        "errors": [],
        "retries": 0,
        "fatal": False,
        "valid": False,
        "auto_fallback": False,
    }

    holder: dict[str, dict] = {"state": dict(init_state)}

    async def _stream(graph):
        async for snapshot in graph.astream(init_state, stream_mode="values"):
            holder["state"] = snapshot
            label = NODE_LABELS.get(snapshot.get("step", ""), "") or snapshot.get("step", "")
            if label:
                yield label

    try:
        with st.status("正在规划行程…", expanded=True) as status:
            progress = st.progress(0, text="正在连接高德 MCP…")
            collected: list[str] = []
            async def _consume(graph):
                generator = _stream(graph)
                while True:
                    try:
                        label = await generator.__anext__()
                    except StopAsyncIteration:
                        break
                    collected.append(label)
                    status.write(f"✓ {label}")
                    progress.progress(min(len(collected) / 9, 1.0), text=f"已完成：{label}")

            async def _run():
                # 会话、工具与图都在同一个事件循环内创建并关闭。
                async with graph_with_session(settings) as graph:
                    await _consume(graph)

            asyncio.run(_run())
            final_state = holder["state"]
            progress.progress(1.0, text="行程生成完成")
            status.update(label="行程规划完成", state="complete", expanded=False)
    except Exception as exc:  # noqa: BLE001 - UI 层兜底
        st.error(f"生成失败：{type(exc).__name__}: {exc}")
        st.info("请检查网络、高德 MCP 可用性与 LLM 配置后重试。")
        return

    markdown = final_state.get("markdown", "")
    st.session_state["markdown"] = markdown
    st.session_state["result_errors"] = list(final_state.get("errors", []))
    if st.session_state["result_errors"]:
        st.warning("部分数据获取失败：" + "；".join(st.session_state["result_errors"][:4]))
    if markdown:
        st.markdown(markdown)
        st.download_button(
            "下载 Markdown 行程表",
            data=markdown.encode("utf-8"),
            file_name=f"{city}_{days}日行程.md",
            mime="text/markdown",
        )


run()
