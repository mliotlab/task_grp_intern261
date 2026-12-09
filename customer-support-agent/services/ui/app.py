"""Unified Streamlit app: Customer Chat UI and Staff Admin Ticket UI (FR-08).

Run locally: streamlit run services/ui/app.py
"""

from __future__ import annotations

import uuid
from typing import Any

import streamlit as st

try:
    from services.ui.api_client import ApiClientError, SupportApiClient
except ModuleNotFoundError:  # pragma: no cover - Docker runs inside /app/ui
    from api_client import ApiClientError, SupportApiClient

STATUS_OPTIONS = ["open", "in_progress", "resolved"]
PRIORITY_OPTIONS = ["all", "low", "medium", "high"]


def _render_assistant_extras(msg: dict[str, Any]) -> None:
    ticket_id = msg.get("ticket_id")
    if msg.get("handoff"):
        suffix = f" (Mã ticket: `{ticket_id}`)" if ticket_id else ""
        st.warning(f"Đã chuyển hội thoại cho nhân viên hỗ trợ{suffix}.")
    elif ticket_id:
        st.success(f"Đã tạo ticket hỗ trợ: `{ticket_id}`")

    citations = msg.get("citations") or []
    if citations:
        with st.expander(f"Trích dẫn ({len(citations)})"):
            for item in citations:
                score = item.get("score")
                score_txt = f" (score: {score:.2f})" if isinstance(score, int | float) else ""
                st.markdown(f"**`{item.get('doc_id', 'unknown')}`**{score_txt}")
                st.caption(item.get("snippet", ""))

    actions = msg.get("actions") or []
    if actions:
        with st.expander(f"Hành động ({len(actions)})"):
            for act in actions:
                icon = "✅" if act.get("ok", True) else "⚠️"
                summary = f" — {act['summary']}" if act.get("summary") else ""
                st.markdown(f"{icon} **`{act.get('tool', 'tool')}`**{summary}")
                if act.get("arguments"):
                    st.json(act["arguments"])


def render_chat_page(client: SupportApiClient) -> None:
    st.title("💬 ShopX Customer Support")
    if "session_id" not in st.session_state:
        st.session_state.session_id = f"sess-{uuid.uuid4().hex[:12]}"
        st.session_state.messages = []

    col_id, col_btn = st.columns([4, 1])
    col_id.caption(f"Session ID: `{st.session_state.session_id}`")
    if col_btn.button("Phiên mới", use_container_width=True):
        st.session_state.session_id = f"sess-{uuid.uuid4().hex[:12]}"
        st.session_state.messages = []
        st.rerun()

    for msg in st.session_state.messages:
        with st.chat_message(msg["role"]):
            st.markdown(msg["content"])
            if msg["role"] == "assistant":
                _render_assistant_extras(msg)

    if prompt := st.chat_input("Hỏi về giao hàng, đổi trả, hoặc tra cứu đơn hàng..."):
        st.session_state.messages.append({"role": "user", "content": prompt})
        with st.chat_message("user"):
            st.markdown(prompt)

        try:
            resp = client.send_chat(st.session_state.session_id, prompt)
        except ApiClientError as exc:
            st.error(f"Không gửi được yêu cầu tới Chat API: {exc}")
            return

        assistant_msg = {
            "role": "assistant",
            "content": resp.get("answer", ""),
            "citations": resp.get("citations", []),
            "actions": resp.get("actions", []),
            "handoff": bool(resp.get("handoff", False)),
            "ticket_id": resp.get("ticket_id"),
        }
        with st.chat_message("assistant"):
            st.markdown(assistant_msg["content"])
            _render_assistant_extras(assistant_msg)
        st.session_state.messages.append(assistant_msg)


def render_admin_page(client: SupportApiClient) -> None:
    st.title("🎫 Admin Ticket Queue")
    f1, f2, f3, f4 = st.columns([2, 2, 2, 1])
    status_filter = f1.selectbox("Trạng thái", ["all", *STATUS_OPTIONS])
    priority_filter = f2.selectbox("Mức ưu tiên", PRIORITY_OPTIONS)
    handoff_only = f3.checkbox("Chỉ xem handoff", value=False)
    if f4.button("Làm mới", use_container_width=True):
        st.rerun()

    try:
        tickets = client.list_tickets(
            status=status_filter,
            priority=priority_filter,
            is_handoff=True if handoff_only else None,
        )
    except ApiClientError as exc:
        if exc.status_code == 404:
            st.warning(
                "Endpoint `/v1/tickets` chưa sẵn sàng trên backend (cần merge PR #147 & #149)."
            )
        else:
            st.error(f"Không tải được danh sách ticket: {exc}")
        return

    if not tickets:
        st.info("Chưa có ticket nào khớp bộ lọc hiện tại.")
        return

    rows = [
        {
            "ticket_id": t["ticket_id"],
            "status": t["status"],
            "priority": t["priority"],
            "is_handoff": t["is_handoff"],
            "category": t["category"],
            "session_id": t["session_id"],
            "created_at": t["created_at"],
        }
        for t in tickets
    ]
    st.dataframe(rows, use_container_width=True, hide_index=True)

    selected_id = st.selectbox("Chọn ticket để xem chi tiết", [t["ticket_id"] for t in tickets])
    ticket = next(t for t in tickets if t["ticket_id"] == selected_id)

    st.subheader(f"Chi tiết {ticket['ticket_id']}")
    m1, m2, m3 = st.columns(3)
    m1.metric("Trạng thái", ticket["status"])
    m2.metric("Ưu tiên", ticket["priority"])
    m3.metric("Handoff", "Có" if ticket["is_handoff"] else "Không")
    st.markdown(f"**Session ID:** `{ticket['session_id']}` · **Tạo lúc:** `{ticket['created_at']}`")
    st.markdown(f"**Tóm tắt yêu cầu:** {ticket['summary']}")
    if ticket.get("conversation_summary"):
        st.markdown("**Tóm tắt hội thoại (Handoff):**")
        st.info(ticket["conversation_summary"])

    cur_idx = STATUS_OPTIONS.index(ticket["status"]) if ticket["status"] in STATUS_OPTIONS else 0
    new_status = st.selectbox("Cập nhật trạng thái", STATUS_OPTIONS, index=cur_idx)
    if st.button("Cập nhật", type="primary"):
        try:
            client.update_ticket_status(ticket["ticket_id"], new_status)
        except ApiClientError as exc:
            st.error(f"Cập nhật thất bại: {exc}")
        else:
            st.success(f"Đã cập nhật {ticket['ticket_id']} -> `{new_status}`.")
            st.rerun()


def run_app(default_page: str = "chat") -> None:
    st.set_page_config(page_title="ShopX Support", page_icon="💬", layout="wide")
    client = SupportApiClient()
    pages = ["Khách hàng (Chat UI)", "Nhân viên (Admin Ticket UI)"]
    choice = st.sidebar.radio("Chế độ giao diện", pages, index=1 if default_page == "admin" else 0)
    st.sidebar.caption(f"API: `{client.base_url}`")
    if choice == pages[0]:
        render_chat_page(client)
    else:
        render_admin_page(client)


if __name__ == "__main__":
    run_app()
