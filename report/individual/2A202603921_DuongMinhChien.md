# Báo cáo cá nhân — Day18 Track3: Memory Systems for AI Agent

## Thông tin và cách tái hiện

- Họ và tên là Dương Minh Chiến, MSSV `2A202603921`.
- Môi trường chạy là Windows 10.0.26200, Python 3.13.2 và pytest 8.4.2. Các dependency được cài từ `lab/config/requirements.txt`.
- Mã, test và ba log của phần bắt buộc nằm trong commit `05d4481de358fbf15af7ced06e562e937728d9cb`. Mã, test và hai log bonus nằm trong commit `dabc4551b560fa6c0ce17a15724605472df99bb9`. [Repo bài lab](https://github.com/duongchien147/K5-L3B-Track3-Day18-DuongMinhChien-2A202603921-MemorySystems4Agent)

Chạy từ thư mục gốc trong PowerShell:

```powershell
python -m venv .venv
$labPython = ".venv/Scripts/python.exe"
& $labPython -m pip install -r lab/config/requirements.txt
& $labPython lab/tools/check_frozen.py
New-Item -ItemType Directory -Force .pytest_cache | Out-Null
& $labPython lab/tools/test_lab.py -q --basetemp ".pytest_cache/run-$([guid]::NewGuid())"
& $labPython lab/src/benchmark.py
```

## Thiết kế bộ nhớ

- **Lịch sử ngắn hạn.** Baseline giữ toàn bộ lượt user và assistant theo cặp user/thread. Câu hỏi cùng thread lấy fact từ các phát biểu của user trong lịch sử. Đổi thread hoặc đổi user tạo ngữ cảnh riêng. [BaselineAgent](../../lab/src/agent_baseline.py)
- **Hồ sơ bền vững.** Advanced lưu các trường như tên, nơi ở, nghề và tùy chọn trả lời vào `User.md` theo user. Fact mới thay giá trị cũ cùng trường và hồ sơ được đọc lại khi tạo agent mới. Bộ trích xuất dựa trên mẫu câu khẳng định tiếng Việt, ưu tiên vế đính chính. Các câu hỏi, giả định, thông tin về người khác và tín hiệu như chuyến công tác hoặc câu đùa được lọc theo mẫu. Đường dẫn dùng tên thư mục tách biệt, mã hóa ID khi cần và kiểm tra đường dẫn thực trước khi truy cập. [AdvancedAgent](../../lab/src/agent_advanced.py) · [UserProfileStore](../../lab/src/memory_store.py)
- **Lịch sử đã nén.** Khi lượng context vượt ngưỡng, Advanced giữ nguyên các tin nhắn gần nhất và chuyển phần cũ sang summary. Summary tái sử dụng fact đã tóm tắt, cập nhật fact mới và giữ một số trích đoạn ngắn. Bộ đếm chỉ tăng khi có message cũ được đưa vào summary. Khi trả lời recall, giá trị trong profile được ưu tiên để correction ở thread khác không bị giá trị cũ trong summary ghi đè. [CompactMemoryManager](../../lab/src/memory_store.py)

## Kết quả benchmark

### Standard

| Agent    | Agent tokens only | Prompt tokens processed | Cross-session recall | Response quality | Memory growth (bytes) | Compactions |
| -------- | ----------------: | ----------------------: | -------------------: | ---------------: | --------------------: | ----------: |
| Baseline |              2263 |                   10340 |                0.000 |            0.000 |                     0 |           0 |
| Advanced |              2498 |                   17997 |                1.000 |            5.000 |                   286 |           0 |

### Long-Context Stress

| Agent    | Agent tokens only | Prompt tokens processed | Cross-session recall | Response quality | Memory growth (bytes) | Compactions |
| -------- | ----------------: | ----------------------: | -------------------: | ---------------: | --------------------: | ----------: |
| Baseline |              2599 |                   21619 |                0.000 |            0.000 |                     0 |           0 |
| Advanced |              2673 |                    7747 |                1.000 |            5.000 |                   272 |           7 |

Benchmark dùng cùng tập input và thứ tự lượt cho cả hai agent. Standard có 101 lượt huấn luyện và 14 câu recall. Stress có 16 lượt huấn luyện và 3 câu recall. Mỗi câu recall chạy trên thread mới ngay sau conversation tương ứng. Mỗi suite và mỗi agent dùng state tạm riêng. Hai lần chạy cho output giống nhau. [Mã benchmark](../../lab/src/benchmark.py) · [Log benchmark](../../lab/results/benchmark.txt)

- **Agent tokens only** cộng ước lượng token của user và assistant cho từng lượt, gồm recall. Estimator bỏ khoảng trắng ở hai đầu và làm tròn lên theo 4 ký tự mỗi token.
- **Prompt tokens processed** cộng context được đưa vào mỗi lượt. Baseline tính lịch sử thread. Advanced tính profile, summary và recent. Cả hai tính câu user hiện tại đúng một lần.
- **Cross-session recall** lấy trung bình điểm từng câu. Chuẩn hóa NFC và `casefold()` trước khi so khớp chuỗi. Khớp hết được 1, khớp một phần được 0,5, còn lại và trường hợp kỳ vọng rỗng được 0.
- **Response quality** lấy trung bình `5 × số chuỗi kỳ vọng xuất hiện / tổng số chuỗi kỳ vọng` trên các câu recall. Câu có danh sách kỳ vọng rỗng được 0.
- **Memory growth** lấy tổng kích thước profile theo user sau suite trừ mốc trước suite. **Compactions** cộng tất cả lần nén trên các thread huấn luyện và recall.

## Phân tích và kiểm chứng

Advanced tìm đủ fact kỳ vọng trong 14/14 câu Standard và 3/3 câu Stress. Baseline đạt 0 ở cả hai vì các câu recall của benchmark đều ở thread mới. Trong Standard, prompt của Advanced cao hơn khoảng 74,1% do hồ sơ được đọc mỗi lượt và các thread ngắn chưa kích hoạt compact. Trong Stress, 7 lần compact giảm lượng prompt từ 21.619 xuống 7.747 token ước lượng, tương đương giảm khoảng 64,2%. Lượng agent token chỉ tăng từ 2.599 lên 2.673 vì chỉ số đó cộng mỗi lượt một lần. Hai suite tăng lần lượt 286 và 272 byte profile. Việc ghi đè theo trường giới hạn tăng trưởng khi một fact được lặp lại.

Một lỗi phát hiện trong thử nghiệm là câu yêu cầu recall không có dấu hỏi có thể bị hiểu thành phát biểu và ghi đè tên hoặc thú cưng. Ca hồi quy thử câu “Nhắc lại giúp mình tên và mình nuôi con gì.”, tạo Advanced mới và xác nhận hồ sơ còn tên cùng thú cưng đã học. Ca này cũng kiểm tra chuyển nơi ở, loại địa danh cũ, bỏ thông tin của người khác và giữ nghề trước hoạt động nhất thời.

Rà soát ngoài dataset phát hiện thêm hai câu về nơi ở tạm thời ghi đè nơi ở thật và câu có “sinh sống tại” bị bỏ qua. Test hồi quy xác nhận “Giờ tôi sinh sống tại Thanh Hóa” cập nhật hồ sơ, sau đó hai câu về việc ở Quy Nhơn hôm nay và công tác ngắn ngày tại Hà Nội không thay đổi nơi ở. Test cũng xác nhận câu “Mình là giáo viên” cập nhật nghề mới.

Bốn test cá nhân kiểm tra đọc/ghi/sửa Markdown và tách user, compact lặp lại với tin nhắn gần nhất và ghi chú cũ, recall qua instance mới với correction, và mức prompt trên thread dài. Kết quả gồm 27 test autograder, 4 test cá nhân và tổng cộng 51 test qua. Checksum khớp cả 39 file khóa. [Test cá nhân](../../lab/tests/student/test_agents.py) · [Log autograder](../../lab/results/pytest-core.txt) · [Log test cá nhân](../../lab/results/pytest-student.txt)

Mô phỏng offline phụ thuộc vào các mẫu câu có sẵn nên có thể bỏ sót câu nói gián tiếp hoặc từ nghề nghiệp lạ. Summary giữ một tập trích đoạn giới hạn nên có thể mất chi tiết ngoài profile. So khớp chuỗi vẫn có thể cho điểm cao nếu câu trả lời chứa cả fact đúng lẫn fact lỗi thời. Vì vậy test correction kiểm tra thêm sự vắng mặt của giá trị cũ. Token ước lượng phục vụ so sánh trong bài và chi phí API thực tế phụ thuộc tokenizer của model.

## Bonus

**B1 — Ngưỡng tin cậy (tối đa 3 điểm).** Quy tắc cho phát biểu khẳng định 0,95 và cho phát biểu mở đầu bằng dấu hiệu phỏng đoán như “có lẽ” hoặc “hình như” 0,45. `PROFILE_CONFIDENCE_THRESHOLD` mặc định là 0,70. Trong phép đối chứng, “Mình tên là Khánh Linh” được lưu ở cả hai ngưỡng. “Có lẽ mình sống ở Tuy Hòa” chỉ được lưu vào hồ sơ và truy xuất được qua instance mới ở ngưỡng 0,40. Các điểm là trọng số heuristic. Hạ ngưỡng tăng khả năng giữ thông tin chưa xác nhận. [Test và log bonus](../../lab/results/bonus-tests.txt)

**B2 — Memory decay (tối đa 3 điểm).** `LAB_MEMORY_TTL_SECONDS=60` đặt thời hạn kể từ lần xác nhận được chấp nhận gần nhất cho từng trường. Sau 59 giây, nơi ở còn truy xuất được. Đúng 60 giây, nơi ở hết hạn trong thread cũ và thread mới của instance khác, còn tên đã được xác nhận lại vẫn truy xuất được. Điều kiện đối chứng với decay tắt vẫn truy xuất nơi ở sau 1.000 giây. Giá trị mặc định `0` tắt decay. Fact có thời hạn được lọc khỏi ngữ cảnh truy xuất nhưng vẫn còn trên đĩa. Hồ sơ có sẵn chưa có dấu thời gian vẫn dùng được và bắt đầu tính thời hạn sau khi được xác nhận lại. TTL ngắn có thể làm agent bỏ qua fact còn đúng. [Test memory decay](../../lab/tests/student/test_bonus.py)

**B3 — Live mode (tối đa 4 điểm).** Hai agent chạy cả offline và live trên cùng hội thoại giả lập, mỗi agent có hai lượt học và một lượt recall ở thread mới. Live dùng Ollama `qwen2.5:3b` trên máy cục bộ. Hai cột token trong bảng dùng cùng estimator của lab. Log chỉ ghi tên model, số liệu tổng hợp và thời gian, không ghi prompt, response hoặc credential. Mỗi lượt live gọi model một lần, tổng cộng sáu lượt live. Chạy Ollama cục bộ không phát sinh phí API, nhưng dùng tài nguyên máy và có độ trễ cao hơn. Với provider từ xa, chi phí và quyền riêng tư phụ thuộc endpoint, model và chính sách lưu dữ liệu. [Log live](../../lab/results/bonus-live.txt)

Trong lần chạy ghi log, Advanced đạt recall 1,000 ở cả offline và live. Baseline đạt 0,000 ở cả hai. Tổng thời gian cho hai agent là 0,03 giây offline và 39,58 giây live. Prompt của Advanced là 88 token ước lượng offline và 360 khi live, gồm cả chỉ dẫn cho model. Phép thử chỉ có một hội thoại ngắn nên phù hợp để xác nhận luồng live, còn chất lượng và độ trễ có thể thay đổi theo model, phần cứng và lượt chạy.

Để tái hiện trên máy có Ollama đang chạy và đã có model:

```powershell
python -m venv .venv/live
$livePython = ".venv/live/Scripts/python.exe"
& $livePython -m pip install langchain-ollama==1.2.0 python-dotenv==1.0.1
$env:LLM_PROVIDER = "ollama"
$env:LLM_MODEL = "qwen2.5:3b"
$env:OLLAMA_BASE_URL = "http://127.0.0.1:11434"
$env:LAB_FORCE_OFFLINE = "0"
$env:LANGSMITH_TRACING = "false"
$env:LANGCHAIN_TRACING_V2 = "false"
$env:LAB_MEMORY_TTL_SECONDS = "0"
$env:PROFILE_CONFIDENCE_THRESHOLD = "0.7"
& $livePython lab/src/benchmark.py --live
```

## Tự đánh giá, AI và nguồn

| Tiêu chí | Điểm tối đa | Bằng chứng kỹ thuật                                                       |
| -------- | ----------: | ------------------------------------------------------------------------- |
| C1–C3    |          30 | Estimator dùng chung, CRUD tách user, test compact lặp lại và bảng Stress |
| C4       |          10 | Recall cùng thread, kiểm tra thread mới và bộ đếm Baseline                |
| C5–C6    |          25 | Test mở lại hồ sơ, đính chính và tách user                                |
| C7–C8    |          20 | Công thức chỉ số, test giao thức và hai lần benchmark cho cùng output     |
| C9–C10   |          15 | Bốn test cá nhân, báo cáo và ba log gắn với commit đã xác minh            |

Có minh chứng kỹ thuật cho **100 điểm bắt buộc** và ba mục **bonus tối đa 10 điểm**. Sau phần mở rộng, 56 test qua, gồm 51 test của phần bắt buộc và 5 test bonus. Hai bảng benchmark bắt buộc giữ nguyên kết quả. Điểm chính thức phụ thuộc phần chấm và vấn đáp.

OpenAI Codex đã gợi ý cách triển khai bộ nhớ theo phiên, hồ sơ `User.md` và compact memory. Codex cũng trực tiếp triển khai mã offline và ba mục bonus, viết test, chạy benchmark offline và live, rồi soạn bản nháp báo cáo. Số liệu được lấy từ các lần chạy thực tế và có log kèm theo. Nguồn tham khảo gồm hợp đồng phép đo, checkpoint và rubric trong repo. [Hợp đồng](../../docs/contracts.md) · [Checkpoint](../../docs/CHECKPOINTS.md) · [Rubric](../../docs/RUBRIC.md)
