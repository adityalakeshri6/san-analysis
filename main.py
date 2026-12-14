import datetime
import io
import json
import os
import urllib.request
import pandas as pd
from fastapi import FastAPI, File, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

app = FastAPI(title="San Analysis | B2B Profit & Ad Intelligence")
app.mount("/static", StaticFiles(directory="static"), name="static")

# Optional: Set these in Render -> Environment Variables (or paste directly) for instant Telegram pings
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "")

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

DEFAULT_ORDERS_DF = pd.read_csv(io.StringIO(DEFAULT_ORDERS_CSV))
DEFAULT_ADS_DF = pd.read_csv(io.StringIO(DEFAULT_ADS_CSV))

# Stores per-ref uploaded sessions in memory so one brand's upload doesn't overwrite the public demo
sessions: dict[str, dict[str, pd.DataFrame]] = {}


def log_event(event_type: str, ref: str = "direct", details: str = ""):
    timestamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    msg = f"[{timestamp}] {event_type} | brand={ref} | {details}"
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


def compute_metrics(orders_df: pd.DataFrame, ads_df: pd.DataFrame, category: str = "All"):
    df = orders_df.copy()
    if category != "All" and "Category" in df.columns:
        df = df[df["Category"] == category]

    df["Net_Profit"] = df["Revenue"] - df["COGS"] - df["Discount"]

    total_rev = float(df["Revenue"].sum())
    total_profit = float(df["Net_Profit"].sum())
    margin_pct = round((total_profit / total_rev * 100), 1) if total_rev > 0 else 0.0
    total_spend = float(ads_df["Spend"].sum())
    roas = round((total_rev / total_spend), 2) if total_spend > 0 else 0.0
    repeat_pct = (
        round((len(df[df["Customer_Type"] == "Repeat"]) / len(df) * 100), 1)
        if len(df) > 0 and "Customer_Type" in df.columns
        else 0.0
    )

    daily = (
        df.groupby("Date", as_index=False)[["Revenue", "Net_Profit"]]
        .sum()
        .sort_values("Date")
    )

    channels = (
        ads_df.groupby("Platform", as_index=False)[["Spend", "Conversions"]]
        .sum()
        .sort_values("Spend", ascending=False)
    )

    group_cols = ["Product_Name", "Category"] if "Category" in df.columns else ["Product_Name"]
    products = (
        df.groupby(group_cols, as_index=False)[["Units", "Revenue", "Net_Profit"]]
        .sum()
        .sort_values("Net_Profit", ascending=False)
    )
    if "Category" not in products.columns:
        products["Category"] = "General"

    products["Margin_Pct"] = (
        (products["Net_Profit"] / products["Revenue"] * 100).fillna(0).round(1)
    )

    categories = ["All"]
    if "Category" in orders_df.columns:
        categories += sorted(orders_df["Category"].dropna().unique().tolist())

    return {
        "kpis": {
            "revenue": total_rev,
            "net_profit": total_profit,
            "margin_pct": margin_pct,
            "ad_spend": total_spend,
            "roas": roas,
            "repeat_pct": repeat_pct,
        },
        "categories": categories,
        "daily": daily.to_dict(orient="records"),
        "channels": channels.to_dict(orient="records"),
        "products": products.to_dict(orient="records"),
    }


@app.get("/")
def serve_home(request: Request):
    ref = request.query_params.get("ref", "direct")
    user_agent = request.headers.get("user-agent", "unknown")[:60]
    log_event("PAGE_OPEN", ref=ref, details=f"ua={user_agent}")
    return FileResponse("static/index.html")


@app.get("/api/dashboard")
def get_dashboard(request: Request, category: str = "All"):
    ref = request.query_params.get("ref", "direct")
    if category != "All":
        log_event("FILTER_USED", ref=ref, details=f"category={category}")

    active_data = sessions.get(
        ref, {"orders": DEFAULT_ORDERS_DF, "ads": DEFAULT_ADS_DF}
    )
    return compute_metrics(active_data["orders"], active_data["ads"], category)


@app.post("/api/upload")
async def upload_data(
    request: Request,
    orders_file: UploadFile = File(...),
    ads_file: UploadFile = File(None),
):
    ref = request.query_params.get("ref", "direct")
    try:
        orders_bytes = await orders_file.read()
        uploaded_orders = pd.read_csv(io.BytesIO(orders_bytes))

        required_cols = {"Date", "Product_Name", "Units", "Revenue", "COGS", "Discount"}
        missing = required_cols - set(uploaded_orders.columns)
        if missing:
            log_event(
                "UPLOAD_SCHEMA_MISMATCH",
                ref=ref,
                details=f"file={orders_file.filename}, missing={sorted(missing)}",
            )
            return JSONResponse(
                status_code=400,
                content={
                    "status": "error",
                    "message": f"Missing required columns: {', '.join(sorted(missing))}",
                },
            )

        uploaded_ads = DEFAULT_ADS_DF.copy()
        if ads_file:
            ads_bytes = await ads_file.read()
            uploaded_ads = pd.read_csv(io.BytesIO(ads_bytes))

        sessions[ref] = {"orders": uploaded_orders, "ads": uploaded_ads}
        log_event(
            "CSV_UPLOADED",
            ref=ref,
            details=f"rows={len(uploaded_orders)}, file={orders_file.filename}",
        )
        return {"status": "ok", "rows_loaded": len(uploaded_orders)}

    except Exception as e:
        log_event("UPLOAD_ERROR", ref=ref, details=str(e))
        return JSONResponse(
            status_code=400,
            content={"status": "error", "message": f"Could not parse CSV: {str(e)}"},
        )
