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


def delete_ids(ids):
    for i in range(0, len(ids), 200):
        db().table("records").delete().in_("id", ids[i:i + 200]).execute()


# ---------- Calculation ----------
def game_balance(rows):
    """Game minutes = 2/3 x study + carry-over - game played. Can go negative."""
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


def parse_ts(s):
    return pd.to_datetime(s, utc=True).to_pydatetime()


# Live clock: refreshes by itself every second while a timer is running
@st.fragment(run_every="1s")
def live_clock(start):
    secs = int((datetime.now(TZ) - start).total_seconds())
    h, rem = divmod(secs, 3600)
    m, s = divmod(rem, 60)
    st.markdown(f"## ⏱️ {h:02d}:{m:02d}:{s:02d}")
    st.caption(f"Earning about {fmt(secs / 60 * RATIO)} of game time so far")


# ---------- Page ----------
st.set_page_config(page_title="Study → Game Time", page_icon="🎮")
st.title("🎮 Study → Game Time")

# Optional password: add APP_PASSWORD to Secrets to enable
if "APP_PASSWORD" in st.secrets:
    if st.text_input("Password", type="password") != st.secrets["APP_PASSWORD"]:
        st.stop()

all_rows = fetch()
timers = [r for r in all_rows if r["type"] == "Timer"]    # a running timer
rows = [r for r in all_rows if r["type"] != "Timer"]      # real records
now = datetime.now(TZ)

balance = game_balance(rows)
available = max(balance, 0)      # never show negative game time as "available"
over = max(-balance, 0)          # how much you have over-gamed

st.metric("Game time available", fmt(available))
st.caption("Every 3 minutes of study earns 2 minutes of game time.")

# Red warning: stays until the over-gamed time has been earned back
if over > 0.5:
    st.error(
        f"🚨 **You played too much!** You are over by **{fmt(over)}**.\n\n"
        f"Earn it back by studying about {fmt(over / RATIO)}. "
        "This warning disappears once you've earned it back."
    )

# ---------- Study timer ----------
st.divider()
st.subheader("⏱️ Study timer")

if "msg" in st.session_state:
    st.success(st.session_state.pop("msg"))

if timers:
    start = parse_ts(timers[-1]["ts"])
    live_clock(start)
    t1, t2 = st.columns(2)
    if t1.button("⏹️ Stop & add", use_container_width=True):
        mins = round((datetime.now(TZ) - start).total_seconds() / 60, 2)
        add("Study", mins)                                 # save the study time first
        delete_ids([t["id"] for t in timers])              # then clear the timer
        st.session_state["msg"] = (
            f"Added {mins:.1f} min of study → +{mins * RATIO:.1f} min of game time.")
        st.rerun()
    if t2.button("✖️ Cancel timer", use_container_width=True):
        delete_ids([t["id"] for t in timers])
        st.session_state["msg"] = "Timer cancelled. Nothing was added."
        st.rerun()
else:
    if st.button("▶️ Start studying", use_container_width=True):
        add("Timer", 0)
        st.rerun()

# ---------- Manual entry ----------
st.divider()
st.subheader("Add time manually")
minutes = st.number_input("Minutes", min_value=1, max_value=1440, value=30, step=5)
b1, b2 = st.columns(2)
if b1.button("📚 Log study", use_container_width=True):
    add("Study", minutes)
    st.rerun()
if b2.button("🎮 Log game", use_container_width=True):
    add("Game", minutes)         # allowed even if it goes over the limit
    st.rerun()

# ---------- Records ----------
st.divider()
st.subheader("Recent records")
if rows:
    df = pd.DataFrame(rows)
    df["ts"] = pd.to_datetime(df["ts"], utc=True).dt.tz_convert(TZ).dt.strftime("%Y-%m-%d %H:%M")
    show = df[["ts", "type", "minutes"]].rename(
        columns={"ts": "Time", "type": "Type", "minutes": "Minutes"})
    st.dataframe(show.iloc[::-1].head(50), use_container_width=True, hide_index=True)
    if st.button("↩️ Undo last record"):
        delete_ids([rows[-1]["id"]])
        st.rerun()
else:
    st.info("No records yet.")

# ---------- Six-month cleanup (balance unchanged) ----------
with st.expander("🧹 Clean up data older than six months"):
    cutoff = now - timedelta(days=KEEP_DAYS)
    old = [r for r in rows if parse_ts(r["ts"]) < cutoff]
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
            delete_ids([r["id"] for r in old])            # then delete old records
            after = game_balance([r for r in fetch() if r["type"] != "Timer"])
            st.success(f"Done. Balance before: {fmt(before)}, after: {fmt(after)}.")
            st.rerun()
    else:
        st.info("Nothing to clean up yet.")
