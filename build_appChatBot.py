from flask import Flask, render_template_string, request, session, jsonify
from pymongo import MongoClient
from sentence_transformers import SentenceTransformer
import google.generativeai as genai
import re
import time

# ==============================
# 1️⃣ CẤU HÌNH FLASK VÀ MONGO
# ==============================
app = Flask(__name__)
app.secret_key = "supersecretkey"

client = MongoClient(
    "mongodb+srv://TongAnhHuy:Anhhuy038202012796@tonganhhuy.tawjbal.mongodb.net/?retryWrites=true&w=majority&appName=TongAnhHuy"
)
db = client["chatbot_db"]
movie_collection = db["movies_collection"]
memory_collection = db["conversation_memory"]

embed_model = SentenceTransformer("all-MiniLM-L6-v2")

genai.configure(api_key="AIzaSyAm5Y6xLrj1iB0Xw1fT3MFYq6RxVB9jv5o")
llm = genai.GenerativeModel("gemini-2.5-pro")

# ==============================
# 2️⃣ HÀM TIỀN XỬ LÝ
# ==============================
def clean_text(text):
    text = str(text).lower()
    text = re.sub(r"<.*?>", " ", text)
    text = re.sub(r"[^a-zA-Z0-9À-ỹ\s]", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text

# ==============================
# 3️⃣ VECTOR SEARCH
# ==============================
def vector_search(user_query, limit=5):
    clean_query = clean_text(user_query)
    query_vector = embed_model.encode([clean_query])[0].tolist()
    pipeline = [
        {
            "$vectorSearch": {
                "index": "vector_index",
                "path": "content_embedding",
                "queryVector": query_vector,
                "numCandidates": 200,
                "limit": limit,
            }
        },
        {"$project": {"title":1, "genres":1, "score":{"$meta":"vectorSearchScore"}}}
    ]
    return list(movie_collection.aggregate(pipeline))

# ==============================
# 4️⃣ MEMORY HỘI THOẠI
# ==============================
def save_memory(session_id, role, text):
    memory_collection.insert_one({"session_id": session_id, "role": role, "text": text})

def load_recent_memory(session_id, limit=5):
    records = list(memory_collection.find({"session_id": session_id}).sort("_id", -1).limit(limit))
    records.reverse()
    return "\n".join([f"{r['role'].upper()}: {r['text']}" for r in records])

# ==============================
# 5️⃣ BUILD PROMPT
# ==============================
def build_prompt(user_query, vector_results, session_id):
    movie_context = "\n".join([f"{r.get('title','N/A')} — {r.get('genres','Không rõ')}" for r in vector_results])
    if not movie_context:
        movie_context = "Không tìm thấy phim liên quan."

    history_context = load_recent_memory(session_id)

    prompt = f"""
Bạn là chatbot tư vấn phim. Trả lời ngắn gọn, chỉ gợi ý tên phim + thể loại khi phù hợp.
Hội thoại gần đây:
{history_context}

Các phim có thể liên quan:
{movie_context}

Câu hỏi mới:
{user_query}

Trả lời ngắn gọn, tự nhiên, chỉ gợi ý phim khi thực sự cần. Kết thúc bằng: "Bạn có muốn tôi giúp thêm gì không?"
"""
    return prompt

# ==============================
# 6️⃣ GENERATE RESPONSE
# ==============================
def generate_response(user_query, session_id):
    save_memory(session_id, "user", user_query)
    results = vector_search(user_query)
    prompt = build_prompt(user_query, results, session_id)

    time.sleep(1)  # Giả lập thinking

    try:
        response = llm.generate_content(prompt)
        answer = getattr(response, "output_text", getattr(response, "text", str(response))).strip()
    except Exception as e:
        print("LLM Error:", e)
        answer = "Xin lỗi, bot gặp lỗi khi gọi LLM. Bạn có muốn tôi giúp thêm gì không?"

    save_memory(session_id, "assistant", answer)
    return answer, results

# ==============================
# 7️⃣ ROUTE AJAX
# ==============================
@app.route("/ask", methods=["POST"])
def ask():
    if "session_id" not in session:
        session["session_id"] = str(id(session))
    session_id = session["session_id"]

    query = request.json.get("query")
    answer, movies = generate_response(query, session_id)

    # Chỉ gửi tên + thể loại, bỏ mô tả dài
    movies_list = [{"title": r.get("title","N/A"), "genres": r.get("genres","Không rõ")} for r in movies]

    return jsonify({
        "answer": answer,
        "movies": movies_list
    })

# ==============================
# 8️⃣ GIAO DIỆN CHAT
# ==============================
html_template = """
<!DOCTYPE html>
<html>
<head>
<title>🎬 Movie Chatbot</title>
<style>
body {font-family: Arial; background: #f4f4f4; padding: 30px;}
.container {background: white; padding: 20px; border-radius: 10px; width: 700px; margin: auto;}
.chat-box {height: 400px; overflow-y: auto; border: 1px solid #ccc; padding: 10px; margin-bottom: 10px;}
.user {color: blue; margin-bottom: 10px;}
.bot {color: green; margin-bottom: 10px;}
textarea {width: 100%; height: 60px; padding: 10px;}
button {padding: 10px 15px; margin-top: 10px;}
</style>
</head>
<body>
<div class="container">
<h2>🎬 Chatbot Tư Vấn Phim</h2>
<div class="chat-box" id="chat-box"></div>
<textarea id="user-input" placeholder="Nhập câu hỏi..."></textarea><br>
<button onclick="sendMessage()">Gửi</button>
</div>
<script>
let conversation = [];

function sendMessage(){
    const query = document.getElementById('user-input').value;
    if(!query) return;

    conversation.push({role:'user', text: query});
    updateChat();

    conversation.push({role:'bot', text:'Bot đang trả lời...'});
    updateChat();
    document.getElementById('user-input').value='';

    fetch('/ask',{
        method:'POST',
        headers:{'Content-Type':'application/json'},
        body: JSON.stringify({query: query})
    }).then(res=>res.json())
      .then(data=>{
          conversation = conversation.filter(c=>!(c.role=='bot' && c.text=='Bot đang trả lời...'));

          let botText = data.answer;
          conversation.push({role:'bot', text: botText});
          
          // Chỉ hiển thị phim nếu có
          if(data.movies.length>0){
              data.movies.forEach(m=>{
                  conversation.push({role:'bot', text:`🎬 ${m.title} — ${m.genres}`});
              });
          }
          updateChat();
      });
}

function updateChat(){
    const chatBox = document.getElementById('chat-box');
    chatBox.innerHTML='';
    conversation.forEach(c=>{
        const div = document.createElement('div');
        div.className=c.role;
        div.innerText=c.role=='user'?`Bạn: ${c.text}`:`Bot: ${c.text}`;
        chatBox.appendChild(div);
    });
    chatBox.scrollTop=chatBox.scrollHeight;
}
</script>
</body>
</html>
"""

@app.route("/", methods=["GET"])
def home():
    if "session_id" not in session:
        session["session_id"] = str(id(session))
    return render_template_string(html_template)

# ==============================
# 9️⃣ RUN FLASK
# ==============================
if __name__ == "__main__":
    app.run(debug=True)
