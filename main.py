import datetime
import io
import json
import os
import re
import threading
import urllib.request
from collections import OrderedDict

import pandas as pd
from fastapi import FastAPI, File, Header, HTTPException, UploadFile
from fastapi.responses import FileResponse

app = FastAPI(title="San Analysis")

TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "")
MAX_BYTES = 5 * 1024 * 1024
MAX_SESSIONS = 100

DEFAULT_ORDERS_CSV = """Date,Order_ID,Product_Name,Category,Units,Revenue,COGS,Discount,Customer_Type
2026-12-01,ORD-1001,Vitamin C Serum,Skincare,2,1598,480,150,New
2026-12-01,ORD-1002,Hydrating Cleanser,Skincare,1,599,180,0,Repeat
2026-12-02,ORD-1003,Aloe Gel,Bodycare,3,897,540,250,New
2026-12-02,ORD-1004,SPF 50 Sunscreen,Suncare,2,1398,420,100,Repeat
2026-12-03,ORD-1005,Niacinamide Serum,Skincare,1,799,240,0,New
2026-12-03,ORD-1006,Vitamin C Serum,Skincare,3,2397,720,200,Repeat
2026-12-04,ORD-1007,Aloe Gel,Bodycare,2,598,360,180,New
2026-12-04,ORD-1008,Under Eye Cream,Skincare,1,649,195,50,Repeat
2026-12-05,ORD-1009,SPF 50 Sunscreen,Suncare,3,2097,630,150,New
2026-12-05,ORD-1010,Hydrating Cleanser,Skincare,2,1198,360,100,Repeat
2026-12-06,ORD-1011,Vitamin C Serum,Skincare,4,3196,960,300,Repeat
2026-12-06,ORD-1012,Niacinamide Serum,Skincare,2,1598,480,150,New
2026-12-07,ORD-1013,Aloe Gel,Bodycare,4,1196,720,350,New
2026-12-07,ORD-1014,SPF 50 Sunscreen,Suncare,1,699,210,0,Repeat
2026-12-08,ORD-1015,Under Eye Cream,Skincare,2,1298,390,100,New
2026-12-08,ORD-1016,Vitamin C Serum,Skincare,2,1598,480,150,Repeat
2026-12-09,ORD-1017,Hydrating Cleanser,Skincare,3,1797,540,150,Repeat
2026-12-09,ORD-1018,Niacinamide Serum,Skincare,1,799,240,50,New
2026-12-10,ORD-1019,SPF 50 Sunscreen,Suncare,2,1398,420,100,Repeat
2026-12-10,ORD-1020,Vitamin C Serum,Skincare,3,2397,720,200,New"""

DEFAULT_ADS_CSV = """Date,Platform,Campaign_Name,Spend,Clicks,Conversions
2026-12-01,Meta,Winter_Glow_Reels,850,142,2
2026-12-02,Meta,Aloe_Clearance_Ad,900,190,1
2026-12-03,Google,Search_Sunscreen_Exact,600,68,2
2026-12-04,Meta,Retargeting_Cart_Drop,500,85,2
2026-12-05,Influencer,Skincare_Creator_01,1200,240,2
2026-12-06,Meta,Winter_Glow_Reels,950,165,2
2026-12-07,Google,Search_Serum_Brand,650,74,2
2026-12-08,Meta,Retargeting_Cart_Drop,550,92,2
2026-12-09,Google,Search_Sunscreen_Exact,600,71,2
2026-12-10,Meta,Winter_Glow_Reels,900,158,2"""

ORDER_TEXT = ["Date", "Product_Name"]
ORDER_NUMS = ["Units", "Revenue", "COGS", "Discount"]
AD_TEXT = ["Platform"]
AD_NUMS = ["Spend", "Conversions"]


def clean(df: pd.DataFrame, text: list, nums: list) -> pd.DataFrame:
    df.columns = df.columns.str.strip()
    missing = set(text + nums) - set(df.columns)
    if missing:
        raise ValueError(f"Missing columns: {', '.join(sorted(missing))}")
    if df.empty:
        raise ValueError("The file has no rows.")
    for col in nums:
        df[col] = pd.to_numeric(df[col], errors="coerce")
        if df[col].isna().any():
            raise ValueError(f"Column {col} has blank or non-numeric values.")
    if "Date" in df.columns:
        dates = pd.to_datetime(df["Date"], format="%Y-%m-%d", errors="coerce")
        if dates.isna().any():
            raise ValueError("Dates must look like 2026-12-01.")
        df["Date"] = dates.dt.strftime("%Y-%m-%d")
    if "Category" in text + list(df.columns):
        df["Category"] = df["Category"].fillna("General").astype(str)
    elif "Product_Name" in df.columns:
        df["Category"] = "General"
    for col in text:
        df[col] = df[col].fillna("Unknown").astype(str)
    return df


DEMO = (
    clean(pd.read_csv(io.StringIO(DEFAULT_ORDERS_CSV)), ORDER_TEXT, ORDER_NUMS),
    clean(pd.read_csv(io.StringIO(DEFAULT_ADS_CSV)), AD_TEXT, AD_NUMS),
)

# One private dataset per browser. Held in memory, so it resets on restart.
sessions: OrderedDict = OrderedDict()


def check_session(session_id: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9-]{16,64}", session_id):
        raise HTTPException(400, "Invalid session. Reload the page.")
    return session_id


def notify(message: str):
    print(message, flush=True)
    if not (TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID):
        return

    def send():
        try:
            url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
            body = json.dumps({"chat_id": TELEGRAM_CHAT_ID, "text": message}).encode()
            req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
            urllib.request.urlopen(req, timeout=3)
        except Exception:
            pass

    threading.Thread(target=send, daemon=True).start()


def percent(part: float, whole: float) -> float:
    return round(part / whole * 100, 1) if whole else 0.0


@app.get("/")
def home(ref: str = "direct"):
    notify(f"PAGE_OPEN brand={ref[:40]} at {datetime.datetime.now(datetime.timezone.utc):%Y-%m-%d %H:%M} UTC")
    return FileResponse("static/index.html")


@app.get("/api/dashboard")
def dashboard(category: str = "All", start: str = "", end: str = "",
              x_session_id: str = Header(...)):
    sid = check_session(x_session_id)
    orders, ads = sessions.get(sid, DEMO)
    categories = sorted(orders["Category"].unique().tolist())

    def in_range(df):
        if df is None or "Date" not in df.columns:
            return df
        if start:
            df = df[df["Date"] >= start]
        if end:
            df = df[df["Date"] <= end]
        return df

    orders, ads = in_range(orders).copy(), in_range(ads)
    if category != "All":
        orders = orders[orders["Category"] == category]
    orders["Profit"] = orders["Revenue"] - orders["COGS"] - orders["Discount"]

    revenue = float(orders["Revenue"].sum())
    profit = float(orders["Profit"].sum())
    # Ad data has no category column, so ad metrics only make sense for "All".
    has_ads = ads is not None and category == "All"
    spend = float(ads["Spend"].sum()) if has_ads else None

    repeat = None
    if "Customer_Type" in orders.columns:
        repeat = percent((orders["Customer_Type"] == "Repeat").sum(), len(orders))

    daily = orders.groupby("Date", as_index=False)[["Revenue", "Profit"]].sum()
    products = (orders.groupby(["Product_Name", "Category"], as_index=False)
                [["Units", "Revenue", "Profit"]].sum())
    products["Margin"] = [percent(p, r) for p, r in zip(products["Profit"], products["Revenue"])]
    channels = (ads.groupby("Platform", as_index=False)[AD_NUMS].sum().to_dict("records")
                if has_ads else [])

    return {
        "demo": sid not in sessions,
        "categories": categories,
        "kpis": {
            "revenue": revenue,
            "profit": profit,
            "margin": percent(profit, revenue),
            "spend": spend,
            "after_ads": None if spend is None else profit - spend,
            "roas": round(revenue / spend, 2) if spend else None,
            "repeat": repeat,
        },
        "daily": daily.to_dict("records"),
        "products": products.to_dict("records"),
        "channels": channels,
    }


def read_csv(upload: UploadFile, text: list, nums: list) -> pd.DataFrame:
    raw = upload.file.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError("File is larger than 5 MB.")
    return clean(pd.read_csv(io.BytesIO(raw)), text, nums)


@app.post("/api/upload")
def upload(orders_file: UploadFile = File(...), ads_file: UploadFile = File(None),
           x_session_id: str = Header(...)):
    sid = check_session(x_session_id)
    try:
        orders = read_csv(orders_file, ORDER_TEXT, ORDER_NUMS)
        ads = read_csv(ads_file, AD_TEXT, AD_NUMS) if ads_file else None
    except Exception as error:
        notify(f"UPLOAD_FAILED {str(error)[:200]}")
        raise HTTPException(400, str(error))
    sessions[sid] = (orders, ads)
    sessions.move_to_end(sid)
    while len(sessions) > MAX_SESSIONS:
        sessions.popitem(last=False)
    notify(f"CSV_UPLOADED rows={len(orders)}")
    return {"rows": len(orders)}


@app.delete("/api/upload")
def reset(x_session_id: str = Header(...)):
    sessions.pop(check_session(x_session_id), None)
    return {"status": "ok"}
