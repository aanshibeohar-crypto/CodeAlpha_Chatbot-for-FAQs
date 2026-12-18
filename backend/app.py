import json, os, re, sqlite3, csv, io, secrets, urllib.request, urllib.error
from datetime import datetime, timezone
from pathlib import Path
from functools import wraps
from flask import Flask, request, jsonify, Response
from dotenv import load_dotenv
from flask_cors import CORS
from itsdangerous import URLSafeTimedSerializer, BadSignature, SignatureExpired
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

BASE=Path(__file__).resolve().parent; DATA_FILE=BASE/'data'/'faqs.json'; DB_FILE=BASE/'lumora.db'; UPLOAD_DIR=BASE/'uploads'
load_dotenv(BASE/'.env')
UPLOAD_DIR.mkdir(exist_ok=True)
THRESHOLD=float(os.getenv('SIMILARITY_THRESHOLD','0.12'))
app=Flask(__name__); app.config['MAX_CONTENT_LENGTH']=8*1024*1024
CORS(app,resources={r'/api/*':{'origins':os.getenv('FRONTEND_ORIGIN','*')}})
SECRET=os.getenv('LUMORA_SECRET_KEY','change-this-development-secret-before-deployment')
serializer=URLSafeTimedSerializer(SECRET)

def clean_text(text):
    text=str(text or '').lower(); text=re.sub(r'[^a-z0-9\s\']',' ',text); return re.sub(r'\s+',' ',text).strip()
def db():
    c=sqlite3.connect(DB_FILE); c.row_factory=sqlite3.Row; return c
def init_db():
    with db() as c:
        c.execute('''CREATE TABLE IF NOT EXISTS questions(id INTEGER PRIMARY KEY AUTOINCREMENT,question TEXT NOT NULL,matched_question TEXT,category TEXT,score REAL,answered INTEGER,created_at TEXT NOT NULL)''')
        c.execute('''CREATE TABLE IF NOT EXISTS feedback(id INTEGER PRIMARY KEY AUTOINCREMENT,question_id INTEGER,helpful INTEGER NOT NULL,created_at TEXT NOT NULL)''')
        c.execute('''CREATE TABLE IF NOT EXISTS chat_messages(id INTEGER PRIMARY KEY AUTOINCREMENT,session_id TEXT NOT NULL,role TEXT NOT NULL,text TEXT NOT NULL,created_at TEXT NOT NULL)''')
        c.execute('''CREATE TABLE IF NOT EXISTS documents(id INTEGER PRIMARY KEY AUTOINCREMENT,filename TEXT NOT NULL,content TEXT NOT NULL,created_at TEXT NOT NULL)''')
        c.execute('''CREATE TABLE IF NOT EXISTS conversations(session_id TEXT PRIMARY KEY,title TEXT NOT NULL,created_at TEXT NOT NULL,updated_at TEXT NOT NULL)''')
        c.execute('''CREATE TABLE IF NOT EXISTS app_meta(key TEXT PRIMARY KEY,value TEXT NOT NULL)''')
        # Clear all pre-5.0 conversation/question history once on first launch.
        # Keep FAQ entries and uploaded PDF knowledge intact.
        reset=c.execute("SELECT value FROM app_meta WHERE key='lumora_5_history_reset'").fetchone()
        if not reset:
            c.execute('DELETE FROM chat_messages')
            c.execute('DELETE FROM conversations')
            c.execute('DELETE FROM questions')
            c.execute('DELETE FROM feedback')
            c.execute("INSERT INTO app_meta(key,value) VALUES('lumora_5_history_reset','done')")
def load_faqs():
    with open(DATA_FILE,encoding='utf-8') as f:return json.load(f)
faqs=load_faqs(); corpus=[]
for f in faqs: corpus.extend([f['question']]+f.get('variations',[]))
owners=[i for i,f in enumerate(faqs) for _ in range(1+len(f.get('variations',[])))]
vectorizer=TfidfVectorizer(preprocessor=clean_text,stop_words='english',ngram_range=(1,2),sublinear_tf=True); faq_matrix=vectorizer.fit_transform(corpus)
def log_question(q,match,score,answered):
    with db() as c:
        cur=c.execute('INSERT INTO questions(question,matched_question,category,score,answered,created_at) VALUES(?,?,?,?,?,?)',(q,match['question'] if match else None,match['category'] if match else None,float(score),int(answered),datetime.now(timezone.utc).isoformat())); return cur.lastrowid
def save_message(sid,role,text):
    now=datetime.now(timezone.utc).isoformat()
    with db() as c:
        c.execute('INSERT INTO chat_messages(session_id,role,text,created_at) VALUES(?,?,?,?)',(sid,role,text,now))
        title=(text[:52]+'…') if role=='user' and len(text)>52 else text[:52]
        c.execute("INSERT INTO conversations(session_id,title,created_at,updated_at) VALUES(?,?,?,?) ON CONFLICT(session_id) DO UPDATE SET updated_at=excluded.updated_at,title=CASE WHEN ?='user' THEN excluded.title ELSE conversations.title END",(sid,title or 'New conversation',now,now,role))

def llm_answer(question, context="", conversation=None):
    """Generate an answer to any question using local Ollama first, then an optional API."""
    system=(
        "You are LUMORA AI, a helpful general-purpose AI assistant. "
        "Answer the user's actual question even when it is unrelated to the saved FAQ knowledge base. "
        "Help with explanations, coding, study, writing, maths, science, planning and everyday questions. "
        "Use supplied FAQ or document context only when relevant; do not force it into unrelated answers. "
        "Be accurate, clear and friendly. State uncertainty instead of inventing facts. "
        "For medical, legal or financial topics, give general information and encourage checking a qualified source."
    )
    messages=[{'role':'system','content':system}]
    if context.strip():
        messages.append({'role':'system','content':'Relevant LUMORA Knowledge Base context (use only if it helps answer this question):\n'+context[:14000]})
    for item in (conversation or [])[-12:]:
        role=item.get('role')
        content=str(item.get('content') or item.get('text') or '').strip()
        if role in ('user','assistant') and content:
            messages.append({'role':role,'content':content[:6000]})
    if not messages or messages[-1].get('role')!='user' or messages[-1].get('content')!=question:
        messages.append({'role':'user','content':question})

    # Local model: works without an API key or internet after the model is downloaded.
    if os.getenv('OLLAMA_ENABLED','true').lower() in ('1','true','yes','on'):
        base=os.getenv('OLLAMA_BASE_URL','http://localhost:11434').rstrip('/')
        model=os.getenv('OLLAMA_MODEL','qwen2.5:3b')
        payload={'model':model,'messages':messages,'stream':False,'options':{'temperature':0.35}}
        req=urllib.request.Request(base+'/api/chat',data=json.dumps(payload).encode(),headers={'Content-Type':'application/json'},method='POST')
        try:
            with urllib.request.urlopen(req,timeout=int(os.getenv('OLLAMA_TIMEOUT','120'))) as res:
                data=json.loads(res.read().decode())
            answer=str((data.get('message') or {}).get('content') or '').strip()
            if answer:
                return answer
        except Exception as exc:
            app.logger.info('Local Ollama unavailable (%s); checking optional API provider.',exc)

    # Optional OpenAI-compatible provider. Keep its key on the backend only.
    key=os.getenv('OPENAI_API_KEY')
    if key:
        endpoint=os.getenv('OPENAI_BASE_URL','https://api.openai.com/v1').rstrip('/')+'/chat/completions'
        model=os.getenv('OPENAI_MODEL','gpt-4o-mini')
        payload={'model':model,'temperature':0.35,'messages':messages}
        req=urllib.request.Request(endpoint,data=json.dumps(payload).encode(),headers={'Authorization':'Bearer '+key,'Content-Type':'application/json'},method='POST')
        try:
            with urllib.request.urlopen(req,timeout=60) as res:data=json.loads(res.read().decode())
            content=data['choices'][0]['message']['content']
            if isinstance(content,list): content='\n'.join(str(x.get('text','')) for x in content if isinstance(x,dict))
            return str(content).strip() or None
        except Exception as exc:
            app.logger.warning('AI provider request failed: %s',exc)
    return None

def admin_required(fn):
    @wraps(fn)
    def wrapped(*a,**kw):
        token=request.headers.get('Authorization','').replace('Bearer ','',1)
        try:
            data=serializer.loads(token,max_age=60*60*8)
            if data.get('role')!='admin': raise BadSignature('role')
        except (BadSignature,SignatureExpired):return jsonify({'error':'Admin login required'}),401
        return fn(*a,**kw)
    return wrapped
@app.get('/api/health')
def health():
    model=os.getenv('OLLAMA_MODEL','qwen2.5:3b')
    ollama_ready=False
    if os.getenv('OLLAMA_ENABLED','true').lower() in ('1','true','yes','on'):
        try:
            base=os.getenv('OLLAMA_BASE_URL','http://localhost:11434').rstrip('/')
            with urllib.request.urlopen(base+'/api/tags',timeout=1.5) as res: tags=json.loads(res.read().decode())
            ollama_ready=any(x.get('name')==model or x.get('name','').startswith(model+':') for x in tags.get('models',[]))
        except Exception:
            ollama_ready=False
    api_ready=bool(os.getenv('OPENAI_API_KEY'))
    return jsonify({'status':'ok','service':'Lumora AI','faq_count':len(faqs),'threshold':THRESHOLD,'features':['general-purpose-ai','local-ollama','104-plus-knowledge-base','pdf-knowledge-upload','optional-faq-grounding','voice-browser-api'],'llm_enabled':bool(ollama_ready or api_ready),'model':model if ollama_ready else (os.getenv('OPENAI_MODEL','gpt-4o-mini') if api_ready else None),'ai_provider':'Ollama' if ollama_ready else ('API' if api_ready else None)})
@app.post('/api/chat')
def chat():
    global faqs, corpus, owners, vectorizer, faq_matrix
    faqs=load_faqs(); corpus=[]; owners=[]
    for i,item in enumerate(faqs):
        for phrase in [item['question']]+item.get('variations',[]): corpus.append(phrase); owners.append(i)
    vectorizer=TfidfVectorizer(preprocessor=clean_text,stop_words='english',ngram_range=(1,2),sublinear_tf=True); faq_matrix=vectorizer.fit_transform(corpus)
    p=request.get_json(silent=True) or {}; q=str(p.get('question','')).strip(); sid=str(p.get('session_id') or 'guest')[:80]; conversation=p.get('conversation') or []
    if not q:return jsonify({'error':'Please enter a question.'}),400
    if len(q)>1000:return jsonify({'error':'Please keep your question under 1,000 characters.'}),400
    scores=cosine_similarity(vectorizer.transform([q]),faq_matrix).ravel(); best=int(scores.argmax()); idx=owners[best]; score=float(scores[best]); match=faqs[idx]; answered=score>=THRESHOLD
    # Search uploaded PDF text as an additional grounding source for retrieval and optional LLM mode.
    doc_answer=None; qterms=set(clean_text(q).split())-{'what','how','when','where','why','the','is','are','for','and','can','you'}
    if qterms:
        with db() as c: docs=c.execute('SELECT filename,content FROM documents ORDER BY id DESC').fetchall()
        for doc in docs:
            paragraphs=[x.strip() for x in re.split(r'(?<=[.!?])\s+|\n+',doc['content']) if len(x.strip())>45]
            ranked=sorted(((len(qterms & set(clean_text(x).split()))/max(1,len(qterms)),x) for x in paragraphs),reverse=True)
            if ranked and ranked[0][0]>=0.35:doc_answer=f"From {doc['filename']}: {ranked[0][1][:1200]}"; break
    context_parts=[]
    if answered: context_parts.append('FAQ: '+match['question']+'\nAnswer: '+match['answer'])
    if doc_answer: context_parts.append(doc_answer)
    # Include a few related FAQ entries as grounding context for generative mode.
    if answered:
        for item in faqs:
            if item['category']==match['category'] and item['question']!=match['question'] and len(context_parts)<5:
                context_parts.append('FAQ: '+item['question']+'\nAnswer: '+item['answer'])
    generated=llm_answer(q,'\n\n'.join(context_parts),conversation)
    if generated: answer=generated; answered=True; source='llm'
    elif doc_answer: answer=doc_answer; answered=True; source='document'
    elif answered: answer=match['answer']; source='faq'
    else: answer="I couldn't reach the AI model just now. Your saved Knowledge Base is still available. To enable answers to any new question, start Ollama and download the configured model (see START_HERE.txt), then try again."; source='fallback'
    faq_match=match if score>=THRESHOLD else None
    qid=log_question(q,faq_match,score,answered)
    related=[f for i,f in enumerate(faqs) if i!=idx and f['category']==match['category']][:3] if faq_match else []
    # LUMORA 5.0 keeps chat messages in the browser session only; no transcript is saved.
    return jsonify({'answer':answer,'matched_question':match['question'] if faq_match and not doc_answer else None,'category':match['category'] if faq_match and not doc_answer else ('Uploaded document' if doc_answer else None),'score':round(score,4),'confidence':round(score*100,1),'answered':answered,'question_id':qid,'related':related,'source':source,'model':os.getenv('OPENAI_MODEL','') if source=='llm' else None})
@app.get('/api/history')
def history():
    sid=str(request.args.get('session_id','guest'))[:80]
    with db() as c: rows=c.execute('SELECT role,text,created_at FROM chat_messages WHERE session_id=? ORDER BY id',(sid,)).fetchall()
    return jsonify({'messages':[dict(x) for x in rows]})
@app.delete('/api/history')
def clear_history():
    sid=str((request.get_json(silent=True) or {}).get('session_id','guest'))[:80]
    with db() as c:c.execute('DELETE FROM chat_messages WHERE session_id=?',(sid,))
    return jsonify({'cleared':True})
@app.post('/api/history/trim')
def trim_latest_exchange():
    sid=str((request.get_json(silent=True) or {}).get('session_id','guest'))[:80]
    with db() as c:
        ids=c.execute('SELECT id FROM chat_messages WHERE session_id=? ORDER BY id DESC LIMIT 2',(sid,)).fetchall()
        if ids:c.executemany('DELETE FROM chat_messages WHERE id=?',[(x['id'],) for x in ids])
    return jsonify({'trimmed':len(ids)})

@app.get('/api/conversations')
def list_conversations():
    with db() as c: rows=c.execute('SELECT session_id,title,created_at,updated_at,(SELECT COUNT(*) FROM chat_messages m WHERE m.session_id=conversations.session_id) message_count FROM conversations ORDER BY updated_at DESC').fetchall()
    return jsonify({'conversations':[dict(x) for x in rows]})
@app.post('/api/conversations')
def create_conversation():
    p=request.get_json(silent=True) or {}; sid=str(p.get('session_id') or secrets.token_urlsafe(24))[:80]; title=str(p.get('title') or 'New conversation')[:80]; now=datetime.now(timezone.utc).isoformat()
    with db() as c:c.execute('INSERT OR IGNORE INTO conversations(session_id,title,created_at,updated_at) VALUES(?,?,?,?)',(sid,title,now,now))
    return jsonify({'session_id':sid,'title':title})
@app.patch('/api/conversations/<sid>')
def rename_conversation(sid):
    title=str((request.get_json(silent=True) or {}).get('title','')).strip()[:80]
    if not title:return jsonify({'error':'A title is required.'}),400
    with db() as c:cur=c.execute('UPDATE conversations SET title=?,updated_at=? WHERE session_id=?',(title,datetime.now(timezone.utc).isoformat(),sid))
    return jsonify({'renamed':cur.rowcount>0})
@app.delete('/api/conversations/<sid>')
def delete_conversation(sid):
    with db() as c:c.execute('DELETE FROM chat_messages WHERE session_id=?',(sid,));c.execute('DELETE FROM conversations WHERE session_id=?',(sid,))
    return jsonify({'deleted':True})

@app.get('/api/faqs')
def get_faqs():
    global faqs
    faqs=load_faqs()
    category=request.args.get('category'); query=clean_text(request.args.get('q','')); items=faqs
    if category and category!='All':items=[f for f in items if f['category']==category]
    if query:items=[f for f in items if query in clean_text(f['question']+' '+f['answer']+' '+' '.join(f.get('variations',[])))]
    return jsonify({'faqs':items,'total':len(items)})
@app.get('/api/categories')
def get_categories():
    global faqs
    faqs=load_faqs()
    counts={}
    for f in faqs:counts[f['category']]=counts.get(f['category'],0)+1
    return jsonify([{'name':k,'count':v} for k,v in counts.items()])
@app.get('/api/analytics')
def analytics():
    with db() as c:
        total=c.execute('SELECT COUNT(*) n FROM questions').fetchone()['n']; answered=c.execute('SELECT COUNT(*) n FROM questions WHERE answered=1').fetchone()['n']; avg=c.execute('SELECT AVG(score) n FROM questions').fetchone()['n'] or 0
        cats=c.execute("SELECT COALESCE(category,'Unmatched') name,COUNT(*) value FROM questions GROUP BY category ORDER BY value DESC").fetchall(); recent=c.execute('SELECT question,matched_question,category,score,answered,created_at FROM questions ORDER BY id DESC LIMIT 8').fetchall()
    return jsonify({'total':total,'answered':answered,'unanswered':total-answered,'average_confidence':round(avg*100,1),'categories':[dict(x) for x in cats],'recent':[dict(x) for x in recent]})
@app.post('/api/feedback')
def feedback():
    p=request.get_json(silent=True) or {}
    try:qid,helpful=int(p['question_id']),int(bool(p['helpful']))
    except (KeyError,ValueError,TypeError):return jsonify({'error':'question_id and helpful are required'}),400
    with db() as c:
        if not c.execute('SELECT id FROM questions WHERE id=?',(qid,)).fetchone():return jsonify({'error':'Question not found'}),404
        c.execute('INSERT INTO feedback(question_id,helpful,created_at) VALUES(?,?,?)',(qid,helpful,datetime.now(timezone.utc).isoformat()))
    return jsonify({'saved':True})
@app.post('/api/documents')
def upload_document():
    f=request.files.get('file')
    if not f or not f.filename.lower().endswith('.pdf'):return jsonify({'error':'Please select a PDF file.'}),400
    file_bytes=f.read()
    if len(file_bytes)>8*1024*1024:return jsonify({'error':'PDF must be smaller than 8 MB.'}),413
    f.stream.seek(0)
    try:
        from pypdf import PdfReader
        reader=PdfReader(f.stream); content='\n'.join((p.extract_text() or '') for p in reader.pages)
    except ImportError:return jsonify({'error':'Install pypdf using pip install pypdf.'}),500
    except Exception:return jsonify({'error':'Could not read this PDF. It may be scanned or protected.'}),400
    if not content.strip():
        try:
            import pytesseract
            from pdf2image import convert_from_bytes
            images=convert_from_bytes(file_bytes,dpi=180)
            content='\n'.join(pytesseract.image_to_string(img) for img in images)
        except Exception: return jsonify({'error':'No selectable text found. For scanned PDFs install Tesseract OCR and pdf2image on the system, plus pytesseract and pdf2image Python packages.'}),400
    if not content.strip():return jsonify({'error':'No readable text could be extracted from this PDF.'}),400
    name=Path(f.filename).name[:120]
    with db() as c:c.execute('INSERT INTO documents(filename,content,created_at) VALUES(?,?,?)',(name,content[:500000],datetime.now(timezone.utc).isoformat()))
    return jsonify({'uploaded':True,'filename':name,'characters':len(content)})
@app.get('/api/documents')
def documents():
    with db() as c:rows=c.execute('SELECT id,filename,created_at FROM documents ORDER BY id DESC').fetchall()
    return jsonify({'documents':[dict(x) for x in rows]})
@app.post('/api/admin/login')
def admin_login():
    p=request.get_json(silent=True) or {}; password=os.getenv('LUMORA_ADMIN_PASSWORD')
    if not password:return jsonify({'error':'Set LUMORA_ADMIN_PASSWORD in the backend environment first.'}),503
    if not secrets.compare_digest(str(p.get('password','')),password):return jsonify({'error':'Incorrect admin password.'}),401
    return jsonify({'token':serializer.dumps({'role':'admin'}),'expires_in':28800})
@app.get('/api/admin/overview')
@admin_required
def admin_overview():
    with db() as c:
        users=c.execute('SELECT COUNT(DISTINCT session_id) n FROM chat_messages').fetchone()['n']; docs=c.execute('SELECT COUNT(*) n FROM documents').fetchone()['n']; feedback_count=c.execute('SELECT COUNT(*) n FROM feedback').fetchone()['n']
    return jsonify({'sessions':users,'documents':docs,'feedback_entries':feedback_count,'faq_count':len(faqs)})
@app.get('/api/admin/faqs')
@admin_required
def admin_faqs(): return jsonify({'faqs':faqs})
@app.post('/api/admin/faqs')
@admin_required
def add_faq():
    p=request.get_json(silent=True) or {}; question=str(p.get('question','')).strip(); answer=str(p.get('answer','')).strip(); category=str(p.get('category','General Information')).strip()
    if not question or not answer:return jsonify({'error':'Question and answer are required.'}),400
    items=load_faqs(); items.append({'question':question[:300],'answer':answer[:3000],'category':category[:80],'variations':[]})
    DATA_FILE.write_text(json.dumps(items,ensure_ascii=False,indent=2),encoding='utf-8')
    return jsonify({'created':True,'faq_count':len(items)}),201
@app.delete('/api/admin/documents/<int:doc_id>')
@admin_required
def delete_document(doc_id):
    with db() as c:cur=c.execute('DELETE FROM documents WHERE id=?',(doc_id,))
    return jsonify({'deleted':cur.rowcount>0})

@app.get('/api/analytics/export')
def export_analytics():
    with db() as c:rows=c.execute('SELECT id,question,matched_question,category,score,answered,created_at FROM questions ORDER BY id DESC').fetchall()
    out=io.StringIO(); w=csv.writer(out); w.writerow(['id','question','matched_question','category','similarity_score','answered','created_at'])
    for r in rows:w.writerow(list(r))
    return Response('\ufeff'+out.getvalue(),mimetype='text/csv',headers={'Content-Disposition':'attachment; filename=lumora-analytics.csv'})
@app.errorhandler(413)
def too_large(_):return jsonify({'error':'File is too large. Maximum upload size is 8 MB.'}),413
if __name__=='__main__':
    init_db(); app.run(host='0.0.0.0',port=int(os.getenv('PORT','5001')),debug=os.getenv('FLASK_DEBUG','0')=='1')
