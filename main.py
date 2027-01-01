import datetime
import io
import json
import os
import urllib.request
import pandas as pd
from fastapi import FastAPI, File, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

app = FastAPI(title="San Analysis | Cricket Academy Analytics")
app.mount("/static", StaticFiles(directory="static"), name="static")

TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "")

DEFAULT_CRICKET_CSV = """Date,Player_Name,Batch,Match_Type,Runs,Balls_Faced,Fours,Sixes,Overs_Bowled,Runs_Conceded,Wickets,Dot_Balls,Attended
2026-12-01,Aarav Sharma,U-16 Morning,Net Session,42,31,5,1,3,18,2,10,Yes
2026-12-01,Rohan Patel,U-16 Morning,Net Session,18,24,2,0,4,34,1,6,Yes
2026-12-01,Kabir Nair,U-19 Evening,Practice Match,64,45,7,2,2,16,1,5,Yes
2026-12-01,Vivaan Mehta,U-14 Morning,Net Session,12,20,1,0,3,29,0,4,No
2026-12-05,Aarav Sharma,U-16 Morning,Practice Match,58,40,6,2,4,22,3,12,Yes
2026-12-05,Rohan Patel,U-16 Morning,Practice Match,24,29,3,0,4,38,0,5,Yes
2026-12-05,Kabir Nair,U-19 Evening,Practice Match,49,38,5,1,3,19,2,9,Yes
2026-12-05,Vivaan Mehta,U-14 Morning,Net Session,28,25,4,0,2,18,1,5,Yes
2026-12-09,Aarav Sharma,U-16 Morning,Practice Match,35,28,4,1,3,15,2,11,Yes
2026-12-09,Rohan Patel,U-16 Morning,Net Session,15,22,1,0,3,28,1,4,Yes
2026-12-09,Kabir Nair,U-19 Evening,Net Session,71,48,8,3,3,21,2,8,Yes
2026-12-09,Vivaan Mehta,U-14 Morning,Practice Match,31,26,3,1,3,24,1,6,Yes"""

DEFAULT_CRICKET_DF = pd.read_csv(io.StringIO(DEFAULT_CRICKET_CSV))

# Isolated in-memory session per academy link (?ref=academy_name)
sessions: dict[str, pd.DataFrame] = {}


def log_event(event_type: str, ref: str = "direct", details: str = ""):
    ts = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    msg = f"[{ts}] {event_type} | academy={ref} | {details}"
    print(msg, flush=True)

    if TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID:
        try:
            url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
            payload = json.dumps({"chat_id": TELEGRAM_CHAT_ID, "text": msg}).encode("utf-8")
            req = urllib.request.Request(
                url, data=payload, headers={"Content-Type": "application/json"}
            )
            urllib.request.urlopen(req, timeout=3)
        except Exception:
            pass


def compute_cricket_dashboard(df: pd.DataFrame, batch: str = "All", player: str = "All"):
    data = df.copy()
    if batch != "All" and "Batch" in data.columns:
        data = data[data["Batch"] == batch]
    if player != "All" and "Player_Name" in data.columns:
        data = data[data["Player_Name"] == player]

    total_runs = int(data["Runs"].sum())
    total_balls = int(data["Balls_Faced"].sum())
    strike_rate = round((total_runs / total_balls) * 100, 1) if total_balls > 0 else 0.0
    total_wickets = int(data["Wickets"].sum())
    total_overs = float(data["Overs_Bowled"].sum())
    runs_conceded = int(data["Runs_Conceded"].sum())
    economy = round(runs_conceded / total_overs, 2) if total_overs > 0 else 0.0
    attendance_pct = (
        round((len(data[data["Attended"] == "Yes"]) / len(data)) * 100, 1)
        if len(data) > 0 and "Attended" in data.columns
        else 0.0
    )

    trend_df = (
        data.groupby("Date", as_index=False)[["Runs", "Wickets", "Runs_Conceded", "Overs_Bowled"]]
        .sum()
        .sort_values("Date")
    )
    trend_df["Economy"] = (trend_df["Runs_Conceded"] / trend_df["Overs_Bowled"].replace(0, 1)).round(2)

    group_cols = ["Player_Name", "Batch"] if "Batch" in data.columns else ["Player_Name"]
    lb = (
        data.groupby(group_cols, as_index=False)[
            ["Runs", "Balls_Faced", "Wickets", "Overs_Bowled", "Runs_Conceded", "Dot_Balls"]
        ]
        .sum()
        .sort_values("Runs", ascending=False)
    )

    rows = []
    for _, r in lb.iterrows():
        p_sr = round((r["Runs"] / r["Balls_Faced"]) * 100, 1) if r["Balls_Faced"] > 0 else 0.0
        p_econ = (
            round(r["Runs_Conceded"] / r["Overs_Bowled"], 2) if r["Overs_Bowled"] > 0 else 0.0
        )
        alert = p_econ > 8.0 or p_sr < 90
        rows.append(
            {
                "player": r["Player_Name"],
                "batch": r["Batch"] if "Batch" in r else "General",
                "runs": int(r["Runs"]),
                "sr": p_sr,
                "wickets": int(r["Wickets"]),
                "economy": p_econ,
                "dots": int(r["Dot_Balls"]),
                "alert": bool(alert),
            }
        )

    batches = ["All"] + (sorted(df["Batch"].dropna().unique().tolist()) if "Batch" in df.columns else [])
    players = ["All"] + (sorted(df["Player_Name"].dropna().unique().tolist()) if "Player_Name" in df.columns else [])

    return {
        "kpis": {
            "runs": total_runs,
            "strike_rate": strike_rate,
            "wickets": total_wickets,
            "economy": economy,
            "attendance_pct": attendance_pct,
        },
        "batches": batches,
        "players": players,
        "trend": trend_df.to_dict(orient="records"),
        "rows": rows,
    }


@app.get("/ping")
def ping():
    return {"status": "awake"}


@app.get("/")
def serve_home(request: Request):
    ref = request.query_params.get("ref", "direct")
    log_event("PAGE_OPEN", ref=ref)
    return FileResponse("static/index.html")


@app.get("/api/dashboard")
def get_dashboard(request: Request, batch: str = "All", player: str = "All"):
    ref = request.query_params.get("ref", "direct")
    if batch != "All" or player != "All":
        log_event("FILTER_USED", ref=ref, details=f"batch={batch}, player={player}")
    active_df = sessions.get(ref, DEFAULT_CRICKET_DF)
    return compute_cricket_dashboard(active_df, batch, player)


@app.post("/api/upload")
async def upload_csv(request: Request, file: UploadFile = File(...)):
    ref = request.query_params.get("ref", "direct")
    try:
        raw = await file.read()
        df = pd.read_csv(io.BytesIO(raw))

        required_cols = {
            "Date",
            "Player_Name",
            "Runs",
            "Balls_Faced",
            "Wickets",
            "Overs_Bowled",
            "Runs_Conceded",
            "Dot_Balls",
        }
        missing = required_cols - set(df.columns)
        if missing:
            log_event("UPLOAD_SCHEMA_MISMATCH", ref=ref, details=f"missing={sorted(missing)}")
            return JSONResponse(
                status_code=400,
                content={
                    "status": "error",
                    "message": f"Missing required columns: {', '.join(sorted(missing))}",
                },
            )

        sessions[ref] = df
        log_event("CSV_UPLOADED", ref=ref, details=f"rows={len(df)}, file={file.filename}")
        return {"status": "ok", "rows": len(df)}
    except Exception as e:
        log_event("UPLOAD_ERROR", ref=ref, details=str(e))
        return JSONResponse(status_code=400, content={"status": "error", "message": str(e)})
