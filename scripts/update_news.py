import datetime
import json
import os
import re
import time
import xml.etree.ElementTree as ET
import requests

DATA_FILE = "data.json"
MAX_VIDEOS_PER_CHANNEL = 3
MAX_NEW_PER_RUN = 2

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip()
GAS_WEBHOOK_URL = os.getenv("GAS_WEBHOOK_URL", "").strip()
GAS_WEBHOOK_TOKEN = os.getenv("GAS_WEBHOOK_TOKEN", "").strip()

GEMINI_TIMEOUT_SECONDS = 75
GEMINI_MAX_RETRIES = 3
GEMINI_RETRY_BASE_DELAY = 5
RATE_LIMIT_RETRY_DELAYS = [65, 90, 120]
PER_VIDEO_SLEEP_SECONDS = 25

ATOM_NS = {
    "atom": "http://www.w3.org/2005/Atom",
    "yt": "http://www.youtube.com/xml/schemas/2015",
    "media": "http://search.yahoo.com/mrss/",
}


def load_data():
    with open(DATA_FILE, "r", encoding="utf-8") as f:
        return json.load(f)


def save_data(data):
    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def fetch_rss_videos(channel_id, limit=MAX_VIDEOS_PER_CHANNEL):
    url = f"https://www.youtube.com/feeds/videos.xml?channel_id={channel_id}"
    resp = requests.get(url, timeout=20)
    if resp.status_code != 200:
        print(f"[WARN] RSS 讀取失敗 ({channel_id}): HTTP {resp.status_code}")
        return []

    root = ET.fromstring(resp.text)
    entries = root.findall("atom:entry", ATOM_NS)
    results = []

    for entry in entries[:limit]:
        vid_el = entry.find("yt:videoId", ATOM_NS)
        title_el = entry.find("atom:title", ATOM_NS)
        pub_el = entry.find("atom:published", ATOM_NS)
        desc_el = entry.find("media:group/media:description", ATOM_NS)

        video_id = (vid_el.text or "").strip() if vid_el is not None else ""
        if not video_id:
            continue

        title = (title_el.text or "").strip() if title_el is not None else ""
        published_raw = (pub_el.text or "").strip() if pub_el is not None else ""
        publish_date = published_raw[:10] if len(published_raw) >= 10 else ""
        description = (desc_el.text or "").strip() if desc_el is not None else ""

        results.append({
            "video_id": video_id,
            "video_url": f"https://www.youtube.com/watch?v={video_id}",
            "title": title,
            "publish_date": publish_date,
            "description": description[:2000],
        })
    return results


def _is_rate_limit_error(err):
    if isinstance(err, requests.exceptions.HTTPError) and err.response is not None:
        return err.response.status_code == 429
    return "429" in str(err) or "Too Many Requests" in str(err)


def _is_retryable_error(err):
    if _is_rate_limit_error(err):
        return True
    if isinstance(err, (requests.exceptions.Timeout, requests.exceptions.ConnectionError)):
        return True
    if isinstance(err, requests.exceptions.HTTPError) and err.response is not None:
        return err.response.status_code in (500, 502, 503, 504)
    msg = str(err)
    return any(code in msg for code in ("500", "502", "503", "504", "timed out", "Timeout"))


def summarize_with_gemini(channel_name, video):
    if not GEMINI_API_KEY:
        return {
            "market_view": f"偵測到新影片：{video['title']}（尚未設定 GEMINI_API_KEY，待補齊摘要）。",
            "key_signals": [f"發布日期：{video['publish_date']}", f"來源頻道：{channel_name}"],
            "risk_notes": ["內容僅供資訊紀錄與學習參考，不構成投資建議。"],
            "status": "NEW_DETECTED",
        }

    prompt = f"""你是財經影音重點整理助手。請依據以下 YouTube 影片資訊，用繁體中文產出簡要、客觀、不構成投資建議的結構化 JSON。

頻道名稱：{channel_name}
影片標題：{video['title']}
發布日期：{video['publish_date']}
影片描述：
{video['description']}

請只回傳合法 JSON，格式如下：
{{
  "market_view": "1~2 句總結核心觀點",
  "key_signals": ["重點觀察 1", "重點觀察 2", "重點觀察 3"],
  "risk_notes": ["風險或紀律提醒 1", "內容僅供參考，不構成投資建議"]
}}"""

    endpoint = f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent"
    headers = {
        "Content-Type": "application/json",
        "x-goog-api-key": GEMINI_API_KEY,
    }
    body = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.2, "responseMimeType": "application/json"},
    }

    last_err = None
    for attempt in range(GEMINI_MAX_RETRIES + 1):
        try:
            resp = requests.post(endpoint, headers=headers, json=body, timeout=GEMINI_TIMEOUT_SECONDS)
            resp.raise_for_status()
            text = resp.json()["candidates"][0]["content"]["parts"][0]["text"].strip()
            text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
            parsed = json.loads(text)
            return {
                "market_view": str(parsed.get("market_view", "")).strip(),
                "key_signals": parsed.get("key_signals", []) if isinstance(parsed.get("key_signals"), list) else [],
                "risk_notes": parsed.get("risk_notes", []) if isinstance(parsed.get("risk_notes"), list) else [],
                "status": "SUMMARIZED",
            }
        except Exception as e:
            last_err = e
            if attempt < GEMINI_MAX_RETRIES and _is_retryable_error(e):
                if _is_rate_limit_error(e):
                    delay = RATE_LIMIT_RETRY_DELAYS[min(attempt, len(RATE_LIMIT_RETRY_DELAYS) - 1)]
                else:
                    delay = GEMINI_RETRY_BASE_DELAY * (2 ** attempt)
                print(
                    f"[RETRY] Gemini 暫時失敗 ({video['video_id']})，第 {attempt + 1}/{GEMINI_MAX_RETRIES} 次重試前等待 {delay} 秒：{e}"
                )
                time.sleep(delay)
                continue
            break

    resp_obj = getattr(last_err, "response", None)
    resp_detail = ""
    if resp_obj is not None and getattr(resp_obj, "text", None):
        resp_detail = f" | 回應內容: {resp_obj.text.strip()[:400]}"

    print(f"[WARN] Gemini 摘要失敗 ({video['video_id']}): {last_err}{resp_detail}")
    return {
        "market_view": f"偵測到新影片：{video['title']}（自動摘要暫時失敗，請稍後檢視）。",
        "key_signals": [f"發布日期：{video['publish_date']}"],
        "risk_notes": ["內容僅供參考，不構成投資建議。"],
        "status": "SUMMARY_FAILED",
    }


def push_to_gas(record):
    if not GAS_WEBHOOK_URL:
        return
    payload = dict(record)
    if GAS_WEBHOOK_TOKEN:
        payload["token"] = GAS_WEBHOOK_TOKEN
    try:
        resp = requests.post(GAS_WEBHOOK_URL, json=payload, timeout=20)
        print(f"[INFO] GAS 回寫 ({record['video_id']}): HTTP {resp.status_code}")
    except Exception as e:
        print(f"[WARN] GAS 回寫失敗 ({record['video_id']}): {e}")


def main():
    data = load_data()
    channels = data.get("channels", [])
    videos = data.get("videos", [])
    existing_ids = {v.get("video_id") for v in videos if v.get("video_id")}
    added = 0
    reached_limit = False

    for ch in channels:
        if reached_limit:
            break
        if not ch.get("enabled", False):
            continue
        channel_id = (ch.get("channel_id") or "").strip()
        if not channel_id:
            print(f"[INFO] 略過尚未填入 channel_id 的頻道：{ch.get('channel_name')}")
            continue

        rss_items = fetch_rss_videos(channel_id)
        for item in rss_items:
            if item["video_id"] in existing_ids:
                continue

            print(f"[NEW] {ch.get('channel_name')} - {item['title']} ({item['video_id']})")
            summary = summarize_with_gemini(ch.get("channel_name", ""), item)

            new_record = {
                "record_id": f"{item['video_id']}_auto",
                "publish_date": item["publish_date"],
                "channel_key": ch.get("channel_key", ""),
                "channel_name": ch.get("channel_name", ""),
                "video_id": item["video_id"],
                "video_url": item["video_url"],
                "title": item["title"],
                "market_view": summary["market_view"],
                "key_signals": summary["key_signals"],
                "risk_notes": summary["risk_notes"],
                "status": summary["status"],
            }

            push_to_gas(new_record)
            videos.append(new_record)
            existing_ids.add(item["video_id"])
            added += 1

            if MAX_NEW_PER_RUN > 0 and added >= MAX_NEW_PER_RUN:
                print(f"[INFO] 已達單次處理上限（{MAX_NEW_PER_RUN} 支），剩餘新影片留待下次執行。")
                reached_limit = True
                break

            if PER_VIDEO_SLEEP_SECONDS > 0:
                time.sleep(PER_VIDEO_SLEEP_SECONDS)

    if added > 0:
        videos.sort(key=lambda x: str(x.get("publish_date", "")), reverse=True)
        data["videos"] = videos
        tz = datetime.timezone(datetime.timedelta(hours=8))
        data["updated_at"] = datetime.datetime.now(tz).isoformat(timespec="seconds")
        save_data(data)
        print(f"[DONE] 共新增 {added} 支影片，已更新 {DATA_FILE}。")
    else:
        print("[DONE] 所有啟用頻道皆無新影片。")


if __name__ == "__main__":
    main()
