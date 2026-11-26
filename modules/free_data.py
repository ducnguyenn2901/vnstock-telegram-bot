# -*- coding: utf-8 -*-
"""
Bộ cung cấp dữ liệu thị trường chứng khoán Việt Nam hoàn toàn miễn phí (Zero-API-Key).
Thay thế trực tiếp cho giao diện vnstock (Market, Reference, Fundamental, Fund, Retail)
bằng các nguồn công khai ổn định:
  1. SSI iBoard Public Chart API (OHLCV cổ phiếu & chỉ số VNINDEX/VN30)
  2. DNSE Public Chart API (Fallback OHLCV)
  3. VPS Public Price Board API (Bảng giá realtime, trần/sàn/tham chiếu, khối ngoại)
  4. Yahoo Finance (yfinance) (Fallback OHLCV, hồ sơ doanh nghiệp, chỉ số tài chính & BCTC)
"""

import datetime
import logging
from typing import Optional

import pandas as pd
import requests
import yfinance as yf

logger = logging.getLogger("FreeData")

_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
    "Accept": "application/json",
}

_INDEX_SYMBOLS = {"VNINDEX", "VN30", "HNXINDEX", "HNX30", "UPCOMINDEX", "VN100"}

# Danh sách VN30 / VN100 dự phòng khi không lấy được từ API
_VN30_FALLBACK = [
    "ACB", "BCM", "BID", "BVH", "CTG", "FPT", "GAS", "GVR", "HDB", "HPG",
    "MBB", "MSN", "MWG", "PLX", "POW", "SAB", "SHB", "SSB", "SSI", "STB",
    "TCB", "TPB", "VCB", "VHM", "VIB", "VIC", "VJC", "VNM", "VPB", "VRE",
]

_VN100_FALLBACK = sorted(list(set(_VN30_FALLBACK + [
    "ANV", "ASM", "BCG", "BMP", "BSR", "BWE", "CII", "CMG", "CTD", "CTR",
    "DBC", "DCM", "DGC", "DGW", "DIG", "DPM", "DRC", "DXG", "DXS", "EIB",
    "EVF", "FRT", "FTS", "GEX", "GMD", "HAG", "HCM", "HDC", "HDG", "HHV",
    "HSG", "HT1", "IMP", "KBC", "KDC", "KDH", "KOS", "LPB", "MSB", "NAB",
    "NKG", "NLG", "NT2", "NVL", "OCB", "ORS", "PAN", "PC1", "PDR", "PHR",
    "PNJ", "PPC", "PTB", "PVD", "PVS", "PVT", "REE", "SBT", "SCS", "SHS",
    "SJS", "SZC", "TCH", "TLG", "VCG", "VCI", "VDS", "VGC", "VHC", "VND",
    "VOS", "VPI", "VTP",
])))


def _parse_date_to_ts(date_str: Optional[str], default_days_ago: int = 365) -> int:
    if not date_str:
        dt = datetime.datetime.now() - datetime.timedelta(days=default_days_ago)
        return int(dt.timestamp())
    if isinstance(date_str, (datetime.date, datetime.datetime)):
        dt = datetime.datetime.combine(date_str, datetime.time.min) if not isinstance(date_str, datetime.datetime) else date_str
        return int(dt.timestamp())
    dt = datetime.datetime.strptime(str(date_str)[:10], "%Y-%m-%d")
    return int(dt.timestamp())


def _to_float(val, default=0.0) -> float:
    try:
        if val is None or val == "":
            return default
        return float(val)
    except (ValueError, TypeError):
        return default


def _fetch_ohlcv_ssi(symbol: str, start_ts: int, end_ts: int, is_index: bool) -> pd.DataFrame:
    url = (
        f"https://iboard-api.ssi.com.vn/statistics/charts/history"
        f"?resolution=1D&symbol={symbol}&from={start_ts}&to={end_ts}"
    )
    r = requests.get(url, headers=_HEADERS, timeout=10)
    r.raise_for_status()
    payload = r.json()
    data = payload.get("data") or {}
    t = data.get("t") or []
    if not t:
        return pd.DataFrame()

    scale = 1.0 if is_index else 1000.0
    times = (
        pd.to_datetime(t, unit="s", utc=True)
        .tz_convert("Asia/Ho_Chi_Minh")
        .tz_localize(None)
        .normalize()
    )
    df = pd.DataFrame({
        "time": times,
        "open": [float(x) * scale for x in data["o"]],
        "high": [float(x) * scale for x in data["h"]],
        "low": [float(x) * scale for x in data["l"]],
        "close": [float(x) * scale for x in data["c"]],
        "volume": [int(float(x)) for x in data["v"]],
    })
    return df.sort_values("time").drop_duplicates(subset=["time"]).reset_index(drop=True)


def _fetch_ohlcv_dnse(symbol: str, start_ts: int, end_ts: int, is_index: bool) -> pd.DataFrame:
    kind = "index" if is_index else "stock"
    url = (
        f"https://api.dnse.com.vn/chart-api/v2/ohlcs/{kind}"
        f"?resolution=1D&symbol={symbol}&from={start_ts}&to={end_ts}"
    )
    r = requests.get(url, headers=_HEADERS, timeout=10)
    r.raise_for_status()
    data = r.json()
    t = data.get("t") or []
    if not t:
        return pd.DataFrame()

    scale = 1.0 if is_index else 1000.0
    times = (
        pd.to_datetime(t, unit="s", utc=True)
        .tz_convert("Asia/Ho_Chi_Minh")
        .tz_localize(None)
        .normalize()
    )
    df = pd.DataFrame({
        "time": times,
        "open": [float(x) * scale for x in data["o"]],
        "high": [float(x) * scale for x in data["h"]],
        "low": [float(x) * scale for x in data["l"]],
        "close": [float(x) * scale for x in data["c"]],
        "volume": [int(float(x)) for x in data["v"]],
    })
    return df.sort_values("time").drop_duplicates(subset=["time"]).reset_index(drop=True)


def _fetch_ohlcv_yfinance(symbol: str, start: Optional[str], end: Optional[str]) -> pd.DataFrame:
    yf_sym = f"{symbol}.VN" if "." not in symbol else symbol
    hist = yf.Ticker(yf_sym).history(start=start, end=end, auto_adjust=False)
    if hist is None or hist.empty:
        return pd.DataFrame()
    hist = hist.reset_index()
    date_col = "Date" if "Date" in hist.columns else hist.columns[0]
    times = pd.to_datetime(hist[date_col]).dt.tz_localize(None).dt.normalize()
    df = pd.DataFrame({
        "time": times,
        "open": hist["Open"].astype(float),
        "high": hist["High"].astype(float),
        "low": hist["Low"].astype(float),
        "close": hist["Close"].astype(float),
        "volume": hist["Volume"].fillna(0).astype(int),
    })
    return df.sort_values("time").drop_duplicates(subset=["time"]).reset_index(drop=True)


class _EquityMarket:
    def __init__(self, symbol: str):
        self.symbol = symbol.upper().strip()

    def ohlcv(self, start: Optional[str] = None, end: Optional[str] = None, **kwargs) -> pd.DataFrame:
        start_ts = _parse_date_to_ts(start, default_days_ago=365)
        end_ts = _parse_date_to_ts(end, default_days_ago=0) + 86400
        is_index = self.symbol in _INDEX_SYMBOLS

        for name, fetcher in (
            ("SSI", lambda: _fetch_ohlcv_ssi(self.symbol, start_ts, end_ts, is_index)),
            ("DNSE", lambda: _fetch_ohlcv_dnse(self.symbol, start_ts, end_ts, is_index)),
        ):
            try:
                df = fetcher()
                if df is not None and not df.empty:
                    return df
            except Exception as e:
                logger.debug(f"{name} OHLCV lỗi cho {self.symbol}: {e}")

        if not is_index and (len(self.symbol) == 3 or self.symbol.startswith(("FUE", "E1V"))):
            try:
                df = _fetch_ohlcv_yfinance(self.symbol, start, end)
                if df is not None and not df.empty:
                    return df
            except Exception as e:
                logger.debug(f"yfinance OHLCV lỗi cho {self.symbol}: {e}")

        return pd.DataFrame()

    def quote(self) -> pd.DataFrame:
        # 1. VPS Public Price Board
        try:
            url = f"https://bgapidatafeed.vps.com.vn/getliststockdata/{self.symbol}"
            r = requests.get(url, headers=_HEADERS, timeout=8)
            r.raise_for_status()
            rows = r.json()
            if isinstance(rows, list) and rows:
                d = rows[0]
                ref_p = _to_float(d.get("r")) * 1000
                last_p = _to_float(d.get("lastPrice")) * 1000
                if last_p <= 0:
                    last_p = ref_p
                ceil_p = _to_float(d.get("c")) * 1000
                floor_p = _to_float(d.get("f")) * 1000
                high_p = _to_float(d.get("highPrice")) * 1000
                low_p = _to_float(d.get("lowPrice")) * 1000
                open_p = _to_float(d.get("openPrice")) * 1000
                vol = _to_float(d.get("lot")) * 10  # VPS lot is in tens of shares
                change = round(last_p - ref_p, 2) if ref_p > 0 else 0.0
                pct_change = round((change / ref_p) * 100, 2) if ref_p > 0 else 0.0
                f_buy = _to_float(d.get("fBVol"))
                f_sell = _to_float(d.get("fSVol"))
                total_val = last_p * vol if last_p > 0 and vol > 0 else 0.0
                return pd.DataFrame([{
                    "symbol": self.symbol,
                    "close_price": last_p,
                    "reference_price": ref_p,
                    "ceiling_price": ceil_p,
                    "floor_price": floor_p,
                    "high_price": high_p,
                    "low_price": low_p,
                    "open_price": open_p,
                    "price_change": change,
                    "percent_change": pct_change,
                    "volume_accumulated": int(vol),
                    "total_value": total_val,
                    "foreign_buy_volume": int(f_buy),
                    "foreign_sell_volume": int(f_sell),
                }])
        except Exception as e:
            logger.debug(f"VPS quote lỗi cho {self.symbol}: {e}")

        # 2. Fallback từ 2 phiên gần nhất của OHLCV
        df = self.ohlcv(start=(datetime.date.today() - datetime.timedelta(days=14)).strftime("%Y-%m-%d"))
        if df is not None and not df.empty:
            last = df.iloc[-1]
            prev = df.iloc[-2] if len(df) >= 2 else last
            close_p = float(last["close"])
            ref_p = float(prev["close"])
            change = close_p - ref_p
            pct = (change / ref_p * 100) if ref_p > 0 else 0.0
            return pd.DataFrame([{
                "symbol": self.symbol,
                "close_price": close_p,
                "reference_price": ref_p,
                "ceiling_price": 0.0,
                "floor_price": 0.0,
                "high_price": float(last["high"]),
                "low_price": float(last["low"]),
                "open_price": float(last["open"]),
                "price_change": change,
                "percent_change": pct,
                "volume_accumulated": int(last["volume"]),
                "total_value": close_p * int(last["volume"]),
                "foreign_buy_volume": 0,
                "foreign_sell_volume": 0,
            }])
        return pd.DataFrame()

    def trades(self) -> pd.DataFrame:
        # Public APIs hiện tại không mở tick-by-tick miễn phí không key
        return pd.DataFrame()


class Market:
    """Giao diện tương thích vnstock.Market sử dụng nguồn công khai miễn phí."""

    def equity(self, symbol: str) -> _EquityMarket:
        return _EquityMarket(symbol)

    def index(self, symbol: str) -> _EquityMarket:
        return _EquityMarket(symbol)


class _IndexRef:
    def members(self, index_name: str) -> pd.DataFrame:
        idx = index_name.upper().strip()
        if idx == "VN30":
            return pd.DataFrame({"symbol": _VN30_FALLBACK})
        return pd.DataFrame({"symbol": _VN100_FALLBACK})


class _CompanyRef:
    def __init__(self, symbol: str):
        self.symbol = symbol.upper().strip()

    def info(self) -> pd.DataFrame:
        try:
            info = yf.Ticker(f"{self.symbol}.VN").info or {}
            if info:
                return pd.DataFrame([{
                    "symbol": self.symbol,
                    "exchange": info.get("exchange", "HOSE"),
                    "company_type": info.get("industry", info.get("sector", "Doanh nghiệp")),
                    "charter_capital": info.get("marketCap", "N/A"),
                    "outstanding_shares": info.get("sharesOutstanding", "N/A"),
                    "ceo_name": (info.get("companyOfficers") or [{}])[0].get("name", "N/A"),
                    "ceo_position": (info.get("companyOfficers") or [{}])[0].get("title", "Đại diện"),
                    "website": info.get("website", "N/A"),
                    "founded_date": "N/A",
                    "listing_date": "N/A",
                    "short_name": info.get("shortName", self.symbol),
                    "overview": info.get("longBusinessSummary", ""),
                }])
        except Exception as e:
            logger.debug(f"yfinance company info lỗi cho {self.symbol}: {e}")
        return pd.DataFrame()

    def shareholders(self) -> pd.DataFrame:
        return pd.DataFrame()

    def officers(self) -> pd.DataFrame:
        return pd.DataFrame()

    def news(self) -> pd.DataFrame:
        try:
            items = yf.Ticker(f"{self.symbol}.VN").news or []
            rows = []
            for it in items[:10]:
                content = it.get("content") or it
                title = content.get("title") or it.get("title", "")
                pub = content.get("pubDate") or it.get("providerPublishTime", "")
                if title:
                    rows.append({"title": title, "publish_date": str(pub)[:16]})
            return pd.DataFrame(rows)
        except Exception as e:
            logger.debug(f"yfinance news lỗi cho {self.symbol}: {e}")
            return pd.DataFrame()

    def events(self) -> pd.DataFrame:
        return pd.DataFrame()


class Reference:
    """Giao diện tương thích vnstock.Reference."""

    def __init__(self):
        self.index = _IndexRef()

    def company(self, symbol: str) -> _CompanyRef:
        return _CompanyRef(symbol)


class _EquityFundamental:
    def __init__(self, symbol: str):
        self.symbol = symbol.upper().strip()

    def ratio(self) -> pd.DataFrame:
        try:
            info = yf.Ticker(f"{self.symbol}.VN").info or {}
            if not info:
                return pd.DataFrame()
            col = "TTM"
            rows = [
                ("Thu nhập trên mỗi cổ phần của 4 quý gần nhất (EPS)", info.get("trailingEps")),
                ("Giá trị sổ sách của cổ phiếu (BVPS)", info.get("bookValue")),
                ("Chỉ số giá thị trường trên thu nhập (P/E)", info.get("trailingPE")),
                ("Chỉ số giá thị trường trên giá trị sổ sách (P/B)", info.get("priceToBook")),
                ("Chỉ số giá thị trường trên doanh thu thuần (P/S)", info.get("priceToSalesTrailing12Months")),
                ("Tỷ suất lợi nhuận trên vốn chủ sở hữu bình quân (ROEA)", (info.get("returnOnEquity") or 0) * 100 if info.get("returnOnEquity") is not None else None),
                ("Tỷ suất sinh lợi trên tổng tài sản bình quân (ROAA)", (info.get("returnOnAssets") or 0) * 100 if info.get("returnOnAssets") is not None else None),
                ("Tỷ suất lợi nhuận gộp biên", (info.get("grossMargins") or 0) * 100 if info.get("grossMargins") is not None else None),
                ("Tỷ suất sinh lợi trên doanh thu thuần", (info.get("profitMargins") or 0) * 100 if info.get("profitMargins") is not None else None),
                ("Beta", info.get("beta")),
                ("Tỷ suất cổ tức", (info.get("dividendYield") or 0) * 100 if info.get("dividendYield") is not None else None),
            ]
            data = [{"item": name, col: val} for name, val in rows if val is not None]
            return pd.DataFrame(data)
        except Exception as e:
            logger.debug(f"yfinance ratio lỗi cho {self.symbol}: {e}")
            return pd.DataFrame()

    def income_statement(self, period: str = "quarter") -> pd.DataFrame:
        try:
            t = yf.Ticker(f"{self.symbol}.VN")
            stmt = t.quarterly_income_stmt if period == "quarter" else t.income_stmt
            if stmt is None or stmt.empty:
                return pd.DataFrame()
            df = stmt.copy()
            df.columns = [c.strftime("%Y-%m-%d") if hasattr(c, "strftime") else str(c) for c in df.columns]
            df.insert(0, "item", df.index.astype(str))
            return df.reset_index(drop=True)
        except Exception as e:
            logger.debug(f"yfinance income_statement lỗi cho {self.symbol}: {e}")
            return pd.DataFrame()


class Fundamental:
    """Giao diện tương thích vnstock.Fundamental."""

    def equity(self, symbol: str) -> _EquityFundamental:
        return _EquityFundamental(symbol)


class Fund:
    """Giao diện tương thích vnstock.Fund lấy dữ liệu CCQ mở từ Fmarket Public API."""

    def listing(self) -> pd.DataFrame:
        try:
            url = "https://api.fmarket.vn/res/products/filter"
            payload = {
                "types": ["NEW_FUND", "TRADING_FUND"],
                "issuerIds": [],
                "sortOrder": "DESC",
                "sortField": "navTo12Months",
                "page": 1,
                "pageSize": 100,
                "isIpo": False,
                "fundAssetTypes": [],
                "bondRemainPeriods": [],
                "searchField": "",
                "isBuyByReward": False,
                "thirdAppIds": [],
            }
            r = requests.post(
                url,
                json=payload,
                headers={**_HEADERS, "Content-Type": "application/json"},
                timeout=12,
            )
            r.raise_for_status()
            rows = (r.json().get("data") or {}).get("rows") or []
            parsed = []
            for row in rows:
                owner = row.get("owner") or {}
                asset_type = row.get("dataFundAssetType") or {}
                nav_change = row.get("productNavChange") or {}
                upd_ms = nav_change.get("updateAt") or row.get("updateAt")
                upd_str = ""
                if upd_ms:
                    try:
                        upd_str = datetime.datetime.fromtimestamp(int(upd_ms) / 1000).strftime("%Y-%m-%d")
                    except (ValueError, TypeError, OSError):
                        upd_str = str(upd_ms)
                parsed.append({
                    "short_name": row.get("shortName") or row.get("code", ""),
                    "name": row.get("name", ""),
                    "fund_type": asset_type.get("name") or row.get("fundType", ""),
                    "fund_owner_name": owner.get("name", ""),
                    "nav": _to_float(row.get("nav"), 0.0),
                    "nav_change_1m": _to_float(nav_change.get("navTo1Months"), 0.0),
                    "nav_change_3m": _to_float(nav_change.get("navTo3Months"), 0.0),
                    "nav_change_6m": _to_float(nav_change.get("navTo6Months"), 0.0),
                    "nav_change_12m": _to_float(nav_change.get("navTo12Months"), 0.0),
                    "nav_change_last_year": _to_float(nav_change.get("navToLastYear"), 0.0),
                    "nav_update_at": upd_str,
                })
            return pd.DataFrame(parsed)
        except Exception as e:
            logger.error(f"Fmarket Fund.listing lỗi: {e}")
            return pd.DataFrame()


class Retail:
    """Giao diện tương thích vnstock.Retail."""

    def exchange_rate(self) -> pd.DataFrame:
        try:
            hist = yf.Ticker("USDVND=X").history(period="5d")
            if hist is not None and not hist.empty:
                rate = float(hist["Close"].iloc[-1])
                return pd.DataFrame([{
                    "currency_code": "USD",
                    "currency_name": "US Dollar",
                    "buy_cash": rate,
                    "buy_transfer": rate,
                    "sell": rate,
                }])
        except Exception as e:
            logger.debug(f"yfinance exchange_rate lỗi: {e}")
        return pd.DataFrame()

    def gold(self) -> pd.DataFrame:
        return pd.DataFrame()
