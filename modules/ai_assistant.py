import logging
from google import genai
from google.genai import types
import config
from modules.reference_data import get_reference_data
from modules.market_data import get_market_quote
from modules.fundamental_data import get_fundamental_data
from modules.technical_analysis import get_technical_analysis
from modules.valuation_stats import get_valuation_and_stats

logger = logging.getLogger("AIAssistant")

GEMINI_MODEL = getattr(config, "GEMINI_MODEL", "gemini-helium")

# Khởi tạo Gemini
API_KEY = (getattr(config, "GEMINI_API_KEY", "") or "").strip()
client = genai.Client(api_key=API_KEY) if API_KEY else None

if not client:
    logger.warning("Chưa cấu hình GEMINI_API_KEY. Tính năng AI sẽ không hoạt động.")


def _format_dict_for_prompt(title, data):
    """Định dạng dữ liệu thành văn bản để gửi cho AI"""
    if not data:
        return f"--- {title} ---\nKhông có dữ liệu\n"
    text = f"--- {title} ---\n"
    for k, v in data.items():
        text += f"{k}: {v}\n"
    return text + "\n"


def _extract_response_text(response) -> str:
    """Lấy text an toàn từ response của Gemini."""
    text = getattr(response, "text", None)
    if text:
        return text.strip()
    return "⚠️ AI không trả về nội dung (có thể do bộ lọc an toàn hoặc phản hồi rỗng)."


def get_ai_evaluation(symbol: str) -> str:
    """Thu thập toàn bộ thông tin mã cổ phiếu và yêu cầu AI phân tích."""
    if not client:
        return "❌ Tính năng AI chưa được cấu hình (Thiếu GEMINI_API_KEY). Hãy cấu hình trong file .env."

    symbol = symbol.upper()
    try:
        # Gom dữ liệu
        ref_data = get_reference_data(symbol)
        mkt_data = get_market_quote(symbol)
        fun_data = get_fundamental_data(symbol)
        ta_data = get_technical_analysis(symbol)
        val_data = get_valuation_and_stats(symbol)

        # Build prompt
        prompt = (
            f"Bạn là một chuyên gia phân tích chứng khoán chuyên nghiệp tại Việt Nam. "
            f"Hãy đánh giá ngắn gọn, súc tích (khoảng 150-250 từ) về mã cổ phiếu {symbol} "
            f"dựa trên các dữ liệu sau đây:\n\n"
        )

        prompt += _format_dict_for_prompt("Hồ sơ công ty", ref_data)
        prompt += _format_dict_for_prompt("Thị trường hiện tại", mkt_data)
        prompt += _format_dict_for_prompt("Kỹ thuật (MA, RSI, BB)", ta_data)
        prompt += _format_dict_for_prompt(
            "Cơ bản & Định giá", {**(fun_data or {}), **(val_data or {})}
        )

        prompt += (
            "Yêu cầu:\n"
            "1. Tóm tắt điểm tích cực và tiêu cực.\n"
            "2. Đưa ra nhận định xu hướng ngắn hạn và dài hạn.\n"
            "3. Kết luận: Có nên cân nhắc MUA, BÁN hay GIỮ không và rủi ro là gì.\n"
            "Định dạng trả về: Sử dụng định dạng văn bản bình thường, có thể dùng emoji."
        )

        response = client.models.generate_content(
            model=GEMINI_MODEL,
            contents=prompt,
        )

        return _extract_response_text(response)

    except Exception as e:
        logger.error(f"Lỗi khi gọi AI phân tích {symbol}: {e}")
        return "❌ Đã có lỗi xảy ra khi kết nối với AI. Vui lòng thử lại sau."


def chat_with_ai(user_message: str, user_id: int = None) -> str:
    """Cho phép chat tự do với AI có bộ nhớ (Memory)."""
    if not client:
        return "❌ Tính năng AI chưa được cấu hình. (Thiếu GEMINI_API_KEY)"

    try:
        import database as db

        system_prompt = (
            "Bạn là trợ lý AI chuyên về chứng khoán Việt Nam (Vnstock Telegram Bot). "
            "Nhiệm vụ của bạn là giải đáp thắc mắc về thị trường, cách đầu tư hoặc cung cấp "
            "thông tin chung cho người dùng bằng tiếng Việt, ngắn gọn, thân thiện và hữu ích. "
            "Nhớ xem lại lịch sử trò chuyện để hiểu bối cảnh và danh mục của người dùng nếu họ đề cập đến."
        )

        history_formatted = []
        if user_id:
            try:
                raw_history = db.get_chat_history(user_id, limit=10)
                for row in raw_history:
                    role = row["role"]
                    # Gemini expects 'user' or 'model'
                    if role not in ("user", "model"):
                        role = "user"
                    history_formatted.append(
                        types.Content(
                            role=role,
                            parts=[types.Part.from_text(text=str(row["content"]))],
                        )
                    )
            except Exception as db_e:
                logger.error(f"Lỗi đọc lịch sử chat: {db_e}")

        # Khởi tạo phiên chat với bộ nhớ
        chat = client.chats.create(
            model=GEMINI_MODEL,
            config=types.GenerateContentConfig(
                system_instruction=system_prompt,
            ),
            history=history_formatted,
        )
        response = chat.send_message(user_message)
        reply = _extract_response_text(response)

        # Lưu vào lịch sử
        if user_id:
            try:
                db.save_chat_message(user_id, "user", user_message)
                db.save_chat_message(user_id, "model", reply)
            except Exception as db_save_e:
                logger.error(f"Lỗi lưu lịch sử chat: {db_save_e}")

        return reply
    except Exception as e:
        logger.error(f"Lỗi AI Chat: {e}")
        return "❌ Xin lỗi, tôi không thể trả lời lúc này do lỗi hệ thống AI."


def evaluate_portfolio(portfolio_str: str) -> str:
    """Đánh giá toàn bộ danh mục của người dùng."""
    if not client:
        return "❌ Tính năng AI chưa được cấu hình. (Thiếu GEMINI_API_KEY)"

    try:
        system_prompt = (
            "Bạn là một Quản lý Quỹ đầu tư xuất sắc tại Việt Nam. Người dùng sẽ cung cấp "
            "trạng thái danh mục cổ phiếu hiện tại của họ (gồm Mã, Khối lượng, Giá vốn, Lãi/Lỗ). "
            "Hãy phân tích xem danh mục này có rủi ro gì không (quá tập trung một ngành, mã nào đang gãy trend, v.v.) "
            "và đưa ra 1-3 lời khuyên cơ cấu lại danh mục. Hãy trả lời ngắn gọn, súc tích."
        )

        prompt = f"Đây là danh mục hiện tại của tôi:\n\n{portfolio_str}\n\nHãy tư vấn giúp tôi!"

        response = client.models.generate_content(
            model=GEMINI_MODEL,
            contents=prompt,
            config=types.GenerateContentConfig(
                system_instruction=system_prompt,
            ),
        )
        return _extract_response_text(response)
    except Exception as e:
        logger.error(f"Lỗi AI Portfolio: {e}")
        return "❌ Có lỗi xảy ra khi AI phân tích danh mục."


def summarize_market_news(max_per_symbol: int = 3) -> str:
    """Cào tin tức từ các nhóm ngành trụ cột để tổng hợp Bản tin toàn thị trường."""
    from modules.news_events import get_company_news

    if not client:
        return "❌ Tính năng AI chưa được cấu hình. (Thiếu GEMINI_API_KEY)"

    # Danh sách mã đại diện cho các nhóm ngành chính trên thị trường
    sector_symbols = {
        "Ngân hàng": ["VCB", "TCB", "MBB"],
        "Chứng khoán": ["SSI", "VND"],
        "Thép & Vật liệu": ["HPG", "HSG"],
        "Bất động sản": ["VHM", "VIC", "NVL"],
        "Bán lẻ & Công nghệ": ["FPT", "MWG"],
        "Dầu khí & Năng lượng": ["GAS", "PVS", "POW"],
        "Tiêu dùng": ["VNM", "MSN"],
    }

    try:
        news_text = ""
        seen_titles = set()

        for sector, symbols in sector_symbols.items():
            sector_items = []
            for sym in symbols:
                res = get_company_news(sym)
                if not res or not res.get("success"):
                    continue

                count = 0
                for item in res.get("news", []):
                    title = (item.get("title") or "").strip()
                    time_str = (item.get("time") or "").strip()
                    if not title or title.lower() in seen_titles:
                        continue

                    seen_titles.add(title.lower())
                    sector_items.append(f"- [{sym}] {title} ({time_str})")
                    count += 1
                    if count >= max_per_symbol:
                        break

            if sector_items:
                news_text += f"\n--- {sector.upper()} ---\n" + "\n".join(sector_items) + "\n"

        if not news_text.strip():
            return "Không có tin tức mới để tổng hợp."

        system_prompt = (
            "Bạn là Biên tập viên Tài chính kỳ cựu. Người dùng cung cấp tin tức tổng hợp từ các "
            "nhóm ngành trụ cột của thị trường chứng khoán Việt Nam. Hãy viết một Bản Tin Thị Trường "
            "(khoảng 200-300 từ), trình bày rõ ràng, dễ đọc trên Telegram, gồm:\n"
            "1. Điểm nhấn nổi bật theo từng nhóm ngành có tin quan trọng.\n"
            "2. Bức tranh xu hướng chung của toàn thị trường.\n"
            "3. Lưu ý ngắn gọn cho nhà đầu tư."
        )

        response = client.models.generate_content(
            model=GEMINI_MODEL,
            contents=f"Tin tức tổng hợp toàn thị trường:\n{news_text}",
            config=types.GenerateContentConfig(
                system_instruction=system_prompt,
            ),
        )
        return _extract_response_text(response)
    except Exception as e:
        logger.error(f"Lỗi AI News: {e}")
        return "❌ Có lỗi xảy ra khi AI tổng hợp tin tức."
    """Cào tin tức từ các mã trụ cột để tổng hợp Bản tin Sáng."""
    from modules.news_events import get_company_news

    if not client:
        return "❌ Tính năng AI chưa được cấu hình. (Thiếu GEMINI_API_KEY)"

    try:
        # Lấy tin tức từ 3 mã đại diện: Ngân hàng, Thép, Chứng khoán
        news_text = ""
        for sym in ["VCB", "HPG", "SSI"]:
            res = get_company_news(sym)
            if res.get("success"):
                news_text += f"\n--- TIN TỨC {sym} ---\n"
                for item in res.get("news", []):
                    news_text += f"- {item['title']} ({item['time']})\n"

        if not news_text.strip():
            return "Không có tin tức mới để tổng hợp."

        system_prompt = (
            "Bạn là Biên tập viên Tài chính kỳ cựu. Người dùng cung cấp tin tức từ các mã trụ cột "
            "của thị trường chứng khoán Việt Nam. Hãy đọc và viết một Bản Tin Sáng (khoảng 150-200 từ), "
            "bao gồm: Điểm nhấn thị trường, Xu hướng chung, và Lưu ý cho nhà đầu tư."
        )

        response = client.models.generate_content(
            model=GEMINI_MODEL,
            contents=f"Tin tức tổng hợp:\n{news_text}",
            config=types.GenerateContentConfig(
                system_instruction=system_prompt,
            ),
        )
        return _extract_response_text(response)
    except Exception as e:
        logger.error(f"Lỗi AI News: {e}")
        return "❌ Có lỗi xảy ra khi AI tổng hợp tin tức."