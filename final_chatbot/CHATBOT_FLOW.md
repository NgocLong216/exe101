# Luồng hoạt động chatbot gợi ý địa điểm

Tài liệu này mô tả runtime hiện tại. Chatbot cần mã nguồn, các package trong
`requirements.txt`, cùng `.env` có `GOOGLE_API_KEY` và `SERP_API_KEY`.
`personalization.db` không cần được chép sẵn: nó được tạo tự động ở lần chạy đầu.
Mặc định chatbot dùng Gemini 3 Flash Preview (`gemini-3-flash-preview`). Có thể
đổi model runtime bằng biến môi trường `GEMINI_MODEL`.

## Điểm vào và dữ liệu vào/ra

Khởi động API bằng `uvicorn app:app --reload`. Client gửi `POST /chat`:

```json
{
  "sessionId": "session-123",
  "userId": "user-456",
  "userProfile": {"tags": ["cà phê", "yên tĩnh"]},
  "message": "Tìm quán cà phê yên tĩnh ở quận 1 để làm việc"
}
```

- `sessionId`: khóa ngữ cảnh hội thoại ngắn hạn trong RAM.
- `userId`: khóa profile trong SQLite; nếu không gửi, chatbot dùng `sessionId`.
- `userProfile`: profile tùy chọn do Spring đồng bộ gián tiếp qua Supabase; v2 ánh
  xạ các tag/hobby/địa điểm yêu thích vào taxonomy để xếp hạng trong request.
- `message`: câu hiện tại của người dùng.

Phản hồi có `status`, `message` và `places`. Mỗi place gồm tên, địa chỉ, tọa
độ, rating/review, giờ mở cửa, loại địa điểm và metadata không gian/tiện ích
nếu SerpAPI cung cấp.

## Luồng của một lượt chat

```text
POST /chat
  -> app.chat: lấy hoặc tạo state của session
  -> agent.run_agent: ghi user event vào SQLite
  -> LangGraph
       -> summarize_memory (khi lịch sử dài)
       -> analyze_and_extract (Gemini tạo SessionIntent)
       -> đủ thông tin? -- không --> provide_additional_info: hỏi làm rõ
                        -- có ----> SerpAPI -> normalize -> filter + rank
                                    -> provide_additional_info (Gemini diễn đạt)
  -> extract_preference_observations
  -> validate_observation + apply_observations
  -> ghi recommendation log, lưu state mới, trả ChatResponse
```

### 1. State phiên

`app.chat()` tạo state cho session mới với `messages`, `summary` và
`last_results`. `last_results` giúp hiểu câu như “lưu quán số 2”. State chỉ ở
RAM nên mất khi server restart; profile SQLite vẫn còn. Khi có quá sáu tin,
`summarize_memory()` dùng LLM tóm tắt phần cũ và chỉ giữ hai tin gần nhất, tránh
prompt tăng vô hạn.

### 2. Evidence trước khi dùng LLM

`run_agent()` tạo event ID duy nhất và ghi `NormalizedEvent(user_text)` vào
`interaction_events` trước khi gọi LLM. Mọi preference lâu dài sau đó phải trỏ
đúng event này và chứa đoạn quote nguyên văn trong `message`. Do đó chatbot
không thể lưu một suy luận không có câu người dùng làm bằng chứng.

### 3. Intent tạm thời

`analyze_and_extract()` gửi câu hiện tại, tối đa bốn tin gần nhất và summary
cho Gemini. `SessionIntent` gồm `venue_type`, `location`, query rộng,
hard/soft preference, cùng `is_clear`, `missing_fields` và câu hỏi làm rõ.

Loại địa điểm và khu vực là tối thiểu. Nếu người dùng mới nói “cà phê quận 1”,
model có thể hỏi thêm một nhu cầu có ảnh hưởng cao (làm việc, trò chuyện,
check-in...) thay vì bắt điền biểu mẫu. Intent được lưu trong `session_states`
hai giờ và không tự trở thành preference dài hạn.

### 4. Tìm và xếp hạng

Khi intent đủ rõ, `fetch_serpapi_candidates()` gọi Google Maps qua SerpAPI với
query chỉ gồm loại địa điểm và khu vực. `normalize_serpapi_places()` chuyển JSON
về DTO nội bộ; địa điểm thiếu tọa độ bị loại để frontend luôn render được bản đồ.

`personalization.ranker.rank_places()` quyết định thứ tự, không để LLM tự chọn:

1. Lọc hard constraint chỉ khi metadata kiểm chứng được; dữ liệu thiếu là
   *unknown*, không phải không phù hợp.
2. Tính `session_match` cho nhu cầu hiện tại (45%).
3. Tính `profile_match` cho sở thích đã xác thực, cả preference âm (25%).
4. Tính chất lượng từ rating/review (20%).
5. Giảm điểm venue đã được giới thiệu nhiều lần cho cùng user (10%).

Mỗi candidate nhận `personalizationScore` và `scoreBreakdown`. Backend lấy năm
kết quả đầu. `build_explanation_context()` chỉ đưa top candidate và preference
thực sự khớp cho Gemini để Gemini giải thích, không thay đổi thứ tự.

### 5. Phản hồi và học preference

`provide_additional_info()` tự xử lý thiếu dữ kiện, lỗi SerpAPI/thiếu key hoặc
không có kết quả. Khi có candidate, Gemini viết câu tiếng Việt dựa trên context
đã giới hạn; mảng `places` trong response luôn đến từ backend đã rank.

Sau phản hồi, `extract_preference_observations()` xem đúng tin người dùng vừa
ghi. Nó có thể tạo preference dài hạn rõ ràng, preference chỉ cho phiên, hoặc
việc chọn một candidate vừa hiện như “lưu quán số 2”. Mỗi observation có
attribute trong `taxonomy.py`, positive/negative, strength, confidence, event
ID và evidence quote. ID được băm ổn định nên cùng dữ liệu không bị lưu trùng.

`validate_observation()` kiểm tra taxonomy, event phải tồn tại/là tin user,
quote phải nằm trong tin gốc, repeated request cần ba event và model inference
không được tạo preference dài hạn. Observation bị từ chối vẫn được audit nhưng
không cập nhật profile. Observation hợp lệ được `apply_observation()` cập nhật
trong một transaction theo nguồn, confidence, chiều thích/không thích và
recency; đồng thời có snapshot trong `profile_versions`.

## Dữ liệu và API quản trị

SQLite `personalization.db` (hoặc `PERSONALIZATION_DB_PATH`) có các bảng:
`interaction_events`, `preference_observations`, `user_preferences`,
`session_states`, `recommendation_logs`, `profile_versions` và
`extraction_batches`.

- `GET /personalization/{user_id}`: profile tổng hợp.
- `GET /personalization/{user_id}/audit`: profile, evidence và validation.
- `DELETE /personalization/{user_id}`: xóa dữ liệu chatbot tạo cho user đó.

## Import lịch sử tùy chọn

`rebuild_personalization.py` không cần để chat hằng ngày. Khi có Firebase export
riêng, người vận hành có thể rebuild sidecar:

```powershell
python rebuild_personalization.py path\to\firebase-export.json --replace
```

Lệnh build vào SQLite staging trước; với `--replace`, database hiện có chỉ bị
thay sau khi mọi batch LLM thành công. JSON nguồn không bao giờ bị chỉnh sửa.
