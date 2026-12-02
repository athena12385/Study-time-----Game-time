from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st
from supabase import create_client

TZ = ZoneInfo("Asia/Kuching")
RATIO = 2 / 3          # game minutes earned per study minute (210 study -> 140 game)
KEEP_DAYS = 183        # about six months


# ---------- Database (Supabase) ----------
@st.cache_resource
def db():
    return create_client(st.secrets["SUPABASE_URL"], st.secrets["SUPABASE_KEY"])


def fetch():
    return db().table("records").select("*").order("ts").execute().data


def add(rtype, minutes, ts=None):
    db().table("records").insert({
        "ts": (ts or datetime.now(TZ)).isoformat(),
        "type": rtype, "minutes": minutes,
    }).execute()


# ---------- Calculation ----------
def game_balance(rows):
    """Available game minutes = 2/3 x study + carry-over - game played."""
    total = 0.0
    for r in rows:
        if r["type"] == "Study":
            total += r["minutes"] * RATIO
        elif r["type"] == "Carry-over":       # stored in game minutes
            total += r["minutes"]
        elif r["type"] == "Game":
            total -= r["minutes"]
    return total


def fmt(m):
    m = round(m)
    sign = "-" if m < 0 else ""
    m = abs(m)
    return f"{sign}{m // 60}h {m % 60}m"


# ---------- Page ----------
st.set_page_config(page_title="Study → Game Time", page_icon="🎮")
st.title("🎮 Study → Game Time")

# Optional password: add APP_PASSWORD to Secrets to enable
if "APP_PASSWORD" in st.secrets:
    if st.text_input("Password", type="password") != st.secrets["APP_PASSWORD"]:
        st.stop()

rows = fetch()
now = datetime.now(TZ)

available = game_balance(rows)
st.metric("Game time available", fmt(available))
st.caption("Every 3 minutes of study earns 2 minutes of game time.")

st.divider()
minutes = st.number_input("Minutes", min_value=1, max_value=600, value=30, step=5)
b1, b2 = st.columns(2)
if b1.button("📚 Log study", use_container_width=True):
    add("Study", minutes)
    st.rerun()
if b2.button("🎮 Log game", use_container_width=True):
    if minutes > available + 1e-9:
        st.error(f"Not enough game time! You can play up to {fmt(available)}.")
    else:
        add("Game", minutes)
        st.rerun()

st.divider()
st.subheader("Recent records")
if rows:
    df = pd.DataFrame(rows)
    df["ts"] = pd.to_datetime(df["ts"], utc=True).dt.tz_convert(TZ).dt.strftime("%Y-%m-%d %H:%M")
    show = df[["ts", "type", "minutes"]].rename(
        columns={"ts": "Time", "type": "Type", "minutes": "Minutes"})
    st.dataframe(show.iloc[::-1].head(50), use_container_width=True, hide_index=True)
    if st.button("↩️ Undo last record"):
        db().table("records").delete().eq("id", rows[-1]["id"]).execute()
        st.rerun()
else:
    st.info("No records yet.")

# ---------- Six-month cleanup (balance unchanged) ----------
with st.expander("🧹 Clean up data older than six months"):
    cutoff = now - timedelta(days=KEEP_DAYS)
    old = [r for r in rows if pd.to_datetime(r["ts"], utc=True) < cutoff]
    st.write(f"Records before {cutoff:%Y-%m-%d}: **{len(old)}**.")
    if len(old) > 1:
        carry = game_balance(old)
        st.write(f"They will be merged into one carry-over record of {fmt(carry)} game time. "
                 "Your current balance stays the same.")
        st.download_button("Download these old records first (CSV)",
                           pd.DataFrame(old).to_csv(index=False).encode("utf-8-sig"),
                           file_name=f"archive_before_{cutoff:%Y%m%d}.csv")
        if st.button("Confirm cleanup"):
            before = game_balance(rows)
            add("Carry-over", carry, ts=cutoff)           # write the carry-over first
            ids = [r["id"] for r in old]
            for i in range(0, len(ids), 200):             # then delete old records
                db().table("records").delete().in_("id", ids[i:i + 200]).execute()
            after = game_balance(fetch())
            st.success(f"Done. Balance before: {fmt(before)}, after: {fmt(after)}.")
            st.rerun()
    else:
        st.info("Nothing to clean up yet.")
