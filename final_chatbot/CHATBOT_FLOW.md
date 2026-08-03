# Luồng chatbot cá nhân hóa linh hoạt

Chatbot dùng FastAPI, LangGraph, Gemini, SerpAPI và SQLite. `personalization.db`
được tạo tự động; Firebase/Supabase nguồn không bị chỉnh sửa.

## API

Client gửi `POST /chat`:

```json
{
  "sessionId": "session-123",
  "userId": "user-456",
  "userProfile": {"tags": ["thích nơi có view đẹp"]},
  "message": "Tìm chỗ ngắm hoàng hôn gần đây"
}
```

- `sessionId`: khóa hội thoại ngắn hạn trong RAM.
- `userId`: khóa profile SQLite; mặc định bằng `sessionId`.
- `userProfile`: profile ngoài tùy chọn, chỉ dùng trong request và không ghi lại.
- `message`: tin nhắn hiện tại.

Response gồm `status`, `message` và `places`.

## Một lượt chat

```text
POST /chat
  -> ghi user event vào SQLite
  -> Gemini trích SessionIntent
       decision=answer  -> trả lời trực tiếp
       decision=clarify -> hỏi đúng một câu
       decision=search  -> SerpAPI
                            -> filter constraint số kiểm chứng được
                            -> semantic rank + quality + novelty
                            -> Gemini diễn đạt top candidates
  -> trích preference observation từ đúng message user
  -> kiểm tra evidence/scope/confidence
  -> cập nhật profile nếu observation được accepted
  -> ghi bot event, impression và recommendation log
```

## Intent không dùng checklist cố định

`SessionIntent.decision` là nguồn quyết định chính:

- `search`: `search_query` đã đủ nghĩa để gọi Google Maps.
- `clarify`: tìm ngay có rủi ro sai đáng kể; hỏi một chi tiết có ảnh hưởng nhất.
- `answer`: message không cần tìm địa điểm.

Không có rule bắt buộc phải có `venue_type`, `location`, ngân sách hoặc mục đích.
Các field này vẫn có thể được LLM điền làm metadata nhưng không khóa flow.

Tiêu chí phiên nằm trong `requirements`:

```json
{
  "text": "không gian phù hợp xe lăn",
  "priority": "hard",
  "evidence_quote": "cần chỗ phù hợp xe lăn"
}
```

## Preference schema mở

Observation dùng `facet + value` thay cho allow-list attribute:

```json
{
  "facet": "accessibility",
  "value": "wheelchair friendly",
  "direction": "positive",
  "scope": "long_term",
  "source": "explicit_statement",
  "strength": 0.9,
  "confidence": 0.9,
  "evidence_event_ids": ["msg_123"],
  "evidence_quotes": {"msg_123": "mình luôn cần chỗ phù hợp xe lăn"}
}
```

Facet được chuẩn hóa thành khóa ổn định nhưng không bị kiểm tra bằng danh sách
cho phép. Backend vẫn bắt buộc:

- evidence event tồn tại và thuộc đúng user;
- event là user text;
- quote xuất hiện nguyên văn trong event;
- request tạm thời không tự biến thành long-term preference;
- repeated request có ít nhất ba event;
- observation đạt ngưỡng confidence;
- observation ID ổn định để xử lý idempotent.

### Học preference gián tiếp từ hành vi lặp lại

Sau mỗi lượt `search`, runtime đọc tối đa 30 `user_text` events gần nhất của
đúng user. Gemini chỉ được tạo `repeated_request` khi cùng nhu cầu có ý nghĩa
tương tự trong ít nhất ba event khác nhau, ví dụ nhiều lần tìm chỗ ít ồn để làm
việc. Mỗi event phải có quote nguyên văn; validator kiểm tra đủ ba event trước
khi profile được cập nhật. Bot text, map impression và một yêu cầu đơn lẻ không
được dùng làm evidence.

SQLite vẫn giữ tên cột vật lý `attribute` để đọc database cũ, nhưng model và API
mới trả field `facet`; không cần migration phá hủy.

## Semantic ranking

SerpAPI trả candidate rộng. Một Gemini structured-output call chấm semantic
match cho tất cả candidate theo requirements hiện tại và profile facet mở.
Metadata candidate được coi là dữ liệu, không phải instruction. Nếu call này
lỗi, ranker dùng lexical fallback để search vẫn hoạt động.

Điểm cuối:

```text
45% session semantic match
25% profile semantic match
20% quality (rating + review)
10% novelty
```

Chỉ minimum-rating rõ ràng mới được backend filter trực tiếp. Rating thiếu được
coi là unknown và không bị loại. Các constraint tự do khác được semantic scorer
đánh giá vì Google Maps thường không có metadata đủ để filter chắc chắn.

## Storage và API quản trị

SQLite có các bảng `interaction_events`, `preference_observations`,
`user_preferences`, `session_states`, `recommendation_logs`, `profile_versions`
và `extraction_batches`.

- `GET /personalization/{user_id}`: profile tổng hợp.
- `GET /personalization/{user_id}/audit`: profile và evidence audit.
- `DELETE /personalization/{user_id}`: xóa sidecar của user, không đụng log nguồn.

## Rebuild lịch sử

```powershell
python rebuild_personalization.py path\to\firebase-export.json --replace
```

Pipeline normalize Firebase events, gom recommendation rounds, trích observation
theo batch/user, validate rồi cập nhật cùng SQLite. Với `--replace`, database
staging chỉ thay database hiện tại khi không có batch extraction lỗi.
