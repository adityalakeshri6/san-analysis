import datetime
import io
import json
import os
import urllib.request
import pandas as pd
from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

app = FastAPI(title="San Analysis | Multi-Sport Academy Analytics")
app.mount("/static", StaticFiles(directory="static"), name="static")

TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "")

DEFAULT_CRICKET_CSV = """Date,Player_Name,Batch,Runs,Balls_Faced,Wickets,Overs_Bowled,Runs_Conceded,Dot_Balls,Attended
2026-12-01,Aarav Sharma,U-16 Morning,42,31,2,3,18,10,Yes
2026-12-01,Rohan Patel,U-16 Morning,18,24,1,4,34,6,Yes
2026-12-01,Kabir Nair,U-19 Evening,64,45,1,2,16,5,Yes
2026-12-01,Vivaan Mehta,U-14 Morning,12,20,0,3,29,4,No
2026-12-05,Aarav Sharma,U-16 Morning,58,40,3,4,22,12,Yes
2026-12-05,Rohan Patel,U-16 Morning,24,29,0,4,38,5,Yes
2026-12-05,Kabir Nair,U-19 Evening,49,38,2,3,19,9,Yes
2026-12-05,Vivaan Mehta,U-14 Morning,28,25,1,2,18,5,Yes
2026-12-09,Aarav Sharma,U-16 Morning,35,28,2,3,15,11,Yes
2026-12-09,Rohan Patel,U-16 Morning,15,22,1,3,28,4,Yes
2026-12-09,Kabir Nair,U-19 Evening,71,48,2,3,21,8,Yes
2026-12-09,Vivaan Mehta,U-14 Morning,31,26,1,3,24,6,Yes"""

DEFAULT_FOOTBALL_CSV = """Date,Player_Name,Batch,Minutes_Played,Goals,Assists,Shots,Shots_On_Target,Passes_Completed,Attended
2026-12-01,Siddharth Rao,U-17 Squad,78,1,1,4,2,38,Yes
2026-12-01,Devansh Kulkarni,U-17 Squad,90,0,0,1,0,22,Yes
2026-12-01,Ananya Joshi,U-15 Girls,65,2,0,5,4,31,Yes
2026-12-05,Siddharth Rao,U-17 Squad,84,0,2,3,1,44,Yes
2026-12-05,Devansh Kulkarni,U-17 Squad,45,0,0,0,0,14,No
2026-12-05,Ananya Joshi,U-15 Girls,70,1,1,4,3,35,Yes
2026-12-09,Siddharth Rao,U-17 Squad,90,2,1,6,4,49,Yes
2026-12-09,Devansh Kulkarni,U-17 Squad,60,0,0,1,0,18,Yes
2026-12-09,Ananya Joshi,U-15 Girls,68,1,0,3,2,29,Yes"""

DEFAULT_BADMINTON_CSV = """Date,Player_Name,Batch,Matches_Played,Wins,Points_Won,Points_Lost,Unforced_Errors,Attended
2026-12-01,Meera Deshmukh,Junior Singles,3,3,63,41,11,Yes
2026-12-01,Karan Sawant,Junior Singles,3,1,48,61,24,Yes
2026-12-01,Riya Verma,U-13 Court A,2,2,42,29,8,Yes
2026-12-05,Meera Deshmukh,Junior Singles,2,2,42,27,7,Yes
2026-12-05,Karan Sawant,Junior Singles,3,1,50,62,22,No
2026-12-05,Riya Verma,U-13 Court A,2,1,38,36,13,Yes
2026-12-09,Meera Deshmukh,Junior Singles,3,2,61,45,10,Yes
2026-12-09,Karan Sawant,Junior Singles,2,0,29,42,19,Yes
2026-12-09,Riya Verma,U-13 Court A,3,3,63,38,9,Yes"""

DEFAULT_DATASETS = {
    "cricket": pd.read_csv(io.StringIO(DEFAULT_CRICKET_CSV)),
    "football": pd.read_csv(io.StringIO(DEFAULT_FOOTBALL_CSV)),
    "badminton": pd.read_csv(io.StringIO(DEFAULT_BADMINTON_CSV)),
}

# Keyed by (ref, sport) so every academy link has isolated data
sessions: dict[tuple[str, str], pd.DataFrame] = {}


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


def compute_sport_dashboard(sport: str, df: pd.DataFrame, batch: str = "All", player: str = "All"):
    data = df.copy()
    if batch != "All" and "Batch" in data.columns:
        data = data[data["Batch"] == batch]
    if player != "All" and "Player_Name" in data.columns:
        data = data[data["Player_Name"] == player]

    attendance_pct = (
        round((len(data[data["Attended"] == "Yes"]) / len(data)) * 100, 1)
        if len(data) > 0 and "Attended" in data.columns
        else 0.0
    )

    batches = ["All"] + sorted(df["Batch"].dropna().unique().tolist()) if "Batch" in df.columns else ["All"]
    players = (
        ["All"] + sorted(df["Player_Name"].dropna().unique().tolist())
        if "Player_Name" in df.columns
        else ["All"]
    )

    if sport == "football":
        goals = int(data["Goals"].sum())
        assists = int(data["Assists"].sum())
        minutes = int(data["Minutes_Played"].sum())
        shots = int(data["Shots"].sum())
        sot = int(data["Shots_On_Target"].sum())
        accuracy = round((sot / shots) * 100, 1) if shots > 0 else 0.0

        trend_df = (
            data.groupby("Date", as_index=False)[["Goals", "Passes_Completed"]]
            .sum()
            .sort_values("Date")
        )
        lb = (
            data.groupby(["Player_Name", "Batch"], as_index=False)[
                ["Minutes_Played", "Goals", "Assists", "Passes_Completed", "Shots", "Shots_On_Target"]
            ]
            .sum()
            .sort_values(["Goals", "Assists"], ascending=False)
        )
        rows = []
        for _, r in lb.iterrows():
            acc = round((r["Shots_On_Target"] / r["Shots"]) * 100, 1) if r["Shots"] > 0 else 0.0
            alert = (r["Minutes_Played"] >= 120 and r["Goals"] == 0 and r["Assists"] == 0) or (
                r["Shots"] >= 3 and acc < 30
            )
            rows.append(
                {
                    "player": r["Player_Name"],
                    "batch": r["Batch"],
                    "m1": int(r["Minutes_Played"]),
                    "m2": int(r["Goals"]),
                    "m3": int(r["Assists"]),
                    "m4": int(r["Passes_Completed"]),
                    "m5": f"{acc}%",
                    "alert": bool(alert),
                }
            )
        return {
            "sport": "football",
            "kpis": [
                {"label": "Goals", "value": str(goals), "tone": "emerald"},
                {"label": "Assists", "value": str(assists), "tone": "sky"},
                {"label": "Shot Accuracy", "value": f"{accuracy}%", "tone": "amber"},
                {"label": "Minutes Played", "value": str(minutes), "tone": "default"},
                {"label": "Attendance", "value": f"{attendance_pct}%", "tone": "default"},
            ],
            "columns": ["Player", "Batch", "Mins", "Goals", "Assists", "Passes", "Shot Acc."],
            "trend_labels": trend_df["Date"].tolist(),
            "trend_primary_label": "Goals",
            "trend_primary": trend_df["Goals"].tolist(),
            "trend_secondary_label": "Passes",
            "trend_secondary": trend_df["Passes_Completed"].tolist(),
            "alert_rule": "Red = 120+ mins with 0 G/A or Shot Acc. < 30%",
            "rows": rows,
            "batches": batches,
            "players": players,
        }

    if sport == "badminton":
        matches = int(data["Matches_Played"].sum())
        wins = int(data["Wins"].sum())
        win_pct = round((wins / matches) * 100, 1) if matches > 0 else 0.0
        pts_won = int(data["Points_Won"].sum())
        pts_lost = int(data["Points_Lost"].sum())
        errors = int(data["Unforced_Errors"].sum())

        trend_df = (
            data.groupby("Date", as_index=False)[["Points_Won", "Unforced_Errors"]]
            .sum()
            .sort_values("Date")
        )
        lb = (
            data.groupby(["Player_Name", "Batch"], as_index=False)[
                ["Matches_Played", "Wins", "Points_Won", "Points_Lost", "Unforced_Errors"]
            ]
            .sum()
            .sort_values("Wins", ascending=False)
        )
        rows = []
        for _, r in lb.iterrows():
            rate = round((r["Wins"] / r["Matches_Played"]) * 100, 1) if r["Matches_Played"] > 0 else 0.0
            err_per_match = (
                round(r["Unforced_Errors"] / r["Matches_Played"], 1)
                if r["Matches_Played"] > 0
                else 0.0
            )
            alert = rate < 50 or err_per_match > 6.5
            rows.append(
                {
                    "player": r["Player_Name"],
                    "batch": r["Batch"],
                    "m1": int(r["Matches_Played"]),
                    "m2": int(r["Wins"]),
                    "m3": f"{rate}%",
                    "m4": f"{r['Points_Won']}/{r['Points_Lost']}",
                    "m5": str(err_per_match),
                    "alert": bool(alert),
                }
            )
        return {
            "sport": "badminton",
            "kpis": [
                {"label": "Matches", "value": str(matches), "tone": "default"},
                {"label": "Win Rate", "value": f"{win_pct}%", "tone": "emerald"},
                {"label": "Points Won", "value": str(pts_won), "tone": "amber"},
                {"label": "Unforced Errors", "value": str(errors), "tone": "sky"},
                {"label": "Attendance", "value": f"{attendance_pct}%", "tone": "default"},
            ],
            "columns": ["Player", "Batch", "Matches", "Wins", "Win %", "Pts W/L", "Err/Match"],
            "trend_labels": trend_df["Date"].tolist(),
            "trend_primary_label": "Points Won",
            "trend_primary": trend_df["Points_Won"].tolist(),
            "trend_secondary_label": "Unforced Errors",
            "trend_secondary": trend_df["Unforced_Errors"].tolist(),
            "alert_rule": "Red = Win % < 50% or Errors/Match > 6.5",
            "rows": rows,
            "batches": batches,
            "players": players,
        }

    # Default: Cricket
    runs = int(data["Runs"].sum())
    balls = int(data["Balls_Faced"].sum())
    sr = round((runs / balls) * 100, 1) if balls > 0 else 0.0
    wickets = int(data["Wickets"].sum())
    overs = float(data["Overs_Bowled"].sum())
    conceded = int(data["Runs_Conceded"].sum())
    econ = round(conceded / overs, 2) if overs > 0 else 0.0

    trend_df = (
        data.groupby("Date", as_index=False)[["Runs", "Runs_Conceded", "Overs_Bowled"]]
        .sum()
        .sort_values("Date")
    )
    trend_df["Economy"] = (trend_df["Runs_Conceded"] / trend_df["Overs_Bowled"].replace(0, 1)).round(2)

    lb = (
        data.groupby(["Player_Name", "Batch"], as_index=False)[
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
                "batch": r["Batch"],
                "m1": int(r["Runs"]),
                "m2": str(p_sr),
                "m3": int(r["Wickets"]),
                "m4": str(p_econ),
                "m5": int(r["Dot_Balls"]),
                "alert": bool(alert),
            }
        )
    return {
        "sport": "cricket",
        "kpis": [
            {"label": "Total Runs", "value": str(runs), "tone": "default"},
            {"label": "Strike Rate", "value": str(sr), "tone": "amber"},
            {"label": "Wickets", "value": str(wickets), "tone": "emerald"},
            {"label": "Economy", "value": str(econ), "tone": "sky"},
            {"label": "Attendance", "value": f"{attendance_pct}%", "tone": "default"},
        ],
        "columns": ["Player", "Batch", "Runs", "SR", "Wickets", "Economy", "Dots"],
        "trend_labels": trend_df["Date"].tolist(),
        "trend_primary_label": "Runs",
        "trend_primary": trend_df["Runs"].tolist(),
        "trend_secondary_label": "Economy",
        "trend_secondary": trend_df["Economy"].tolist(),
        "alert_rule": "Red = Economy > 8.0 or SR < 90",
        "rows": rows,
        "batches": batches,
        "players": players,
    }


@app.get("/ping")
def ping():
    return {"status": "awake"}


@app.get("/")
def serve_home(request: Request):
    ref = request.query_params.get("ref", "direct")
    sport = request.query_params.get("sport", "cricket").lower()
    log_event("PAGE_OPEN", ref=ref, details=f"sport={sport}")
    return FileResponse("static/index.html")


@app.get("/api/dashboard")
def get_dashboard(
    request: Request,
    sport: str = "cricket",
    batch: str = "All",
    player: str = "All",
):
    sport = sport.lower() if sport.lower() in DEFAULT_DATASETS else "cricket"
    ref = request.query_params.get("ref", "direct")
    if batch != "All" or player != "All":
        log_event("FILTER_USED", ref=ref, details=f"sport={sport}, batch={batch}, player={player}")
    df = sessions.get((ref, sport), DEFAULT_DATASETS[sport])
    return compute_sport_dashboard(sport, df, batch, player)


@app.post("/api/upload")
async def upload_csv(
    request: Request,
    sport: str = Form("cricket"),
    file: UploadFile = File(...),
):
    sport = sport.lower() if sport.lower() in DEFAULT_DATASETS else "cricket"
    ref = request.query_params.get("ref", "direct")
    try:
        raw = await file.read()
        df = pd.read_csv(io.BytesIO(raw))
        if "Player_Name" not in df.columns:
            return JSONResponse(
                status_code=400,
                content={"status": "error", "message": "CSV must include a Player_Name column."},
            )
        sessions[(ref, sport)] = df
        log_event("CSV_UPLOADED", ref=ref, details=f"sport={sport}, rows={len(df)}, file={file.filename}")
        return {"status": "ok", "rows": len(df)}
    except Exception as e:
        log_event("UPLOAD_ERROR", ref=ref, details=str(e))
        return JSONResponse(status_code=400, content={"status": "error", "message": str(e)})
