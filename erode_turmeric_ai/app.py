import os, sqlite3, csv, io
from datetime import datetime
from pathlib import Path
from flask import Flask, render_template, request, jsonify, redirect, url_for, flash
from werkzeug.utils import secure_filename
from dotenv import load_dotenv
from PIL import Image, ImageStat

load_dotenv()
ROOT = Path(__file__).resolve().parent
UPLOAD_DIR = ROOT / "static" / "uploads"
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
DB_PATH = ROOT / "turmeric.db"
ALLOWED = {"png", "jpg", "jpeg", "webp"}

app = Flask(__name__)
app.secret_key = os.getenv("SECRET_KEY", "change-this-development-secret")
app.config["MAX_CONTENT_LENGTH"] = 5 * 1024 * 1024

def db():
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    return con

def init_db():
    with db() as con:
        con.executescript("""
        CREATE TABLE IF NOT EXISTS assessments(
          id INTEGER PRIMARY KEY AUTOINCREMENT, farmer_name TEXT, variety TEXT,
          image_name TEXT, visual_grade TEXT, visual_note TEXT,
          curcumin REAL, moisture REAL, created_at TEXT
        );
        CREATE TABLE IF NOT EXISTS listings(
          id INTEGER PRIMARY KEY AUTOINCREMENT, farmer_name TEXT, phone TEXT,
          variety TEXT, quantity REAL, expected_price REAL, notes TEXT,
          created_at TEXT
        );
        CREATE TABLE IF NOT EXISTS market_prices(
          id INTEGER PRIMARY KEY AUTOINCREMENT, market_date TEXT, market TEXT,
          variety TEXT, min_price REAL, max_price REAL, modal_price REAL
        );
        """)
        count = con.execute("SELECT COUNT(*) FROM market_prices").fetchone()[0]
        if count == 0:
            demo = [
              ("2026-01-01","Erode","Finger",14000,16000,15000),
              ("2026-01-02","Erode","Finger",14200,16200,15200),
              ("2026-01-03","Erode","Finger",14500,16500,15500),
              ("2026-01-04","Erode","Bulb",13000,15000,14000),
              ("2026-01-05","Erode","Bulb",13200,15200,14200),
              ("2026-01-06","Erode","Finger",14300,16300,15300),
              ("2026-01-07","Erode","Finger",14600,16600,15600),
            ]
            con.executemany("INSERT INTO market_prices(market_date,market,variety,min_price,max_price,modal_price) VALUES(?,?,?,?,?,?)", demo)

def visual_assessment(path):
    """A basic image-colour screening demo, not a certified grading instrument."""
    image = Image.open(path).convert("RGB").resize((160,160))
    pixels = list(image.getdata())
    # Approximate yellow/orange pixel proportion using simple RGB rules.
    yellow = sum(1 for r,g,b in pixels if r > 100 and g > 65 and r > g*1.03 and g > b*1.12)
    ratio = yellow / max(len(pixels), 1)
    brightness = sum(ImageStat.Stat(image).mean) / 3
    if ratio >= 0.45 and brightness >= 75:
        grade, note = "Visual Grade A", "Strong yellow/orange appearance detected."
    elif ratio >= 0.25:
        grade, note = "Visual Grade B", "Moderate yellow/orange appearance detected."
    else:
        grade, note = "Needs Manual Inspection", "Colour signal is weak or image conditions may affect the result."
    return grade, note, round(ratio*100, 1)

def get_market_rows():
    with db() as con:
        return con.execute("SELECT * FROM market_prices ORDER BY market_date DESC LIMIT 30").fetchall()

def price_prediction(variety, visual_grade, curcumin, moisture):
    """Small transparent baseline trained from the local CSV/demo observations.
    Replace with a larger verified AGMARKNET/Erode dataset before real use.
    """
    import pandas as pd
    from sklearn.ensemble import RandomForestRegressor
    data_path = ROOT / "data" / "market_prices.csv"
    data = pd.read_csv(data_path)
    data["variety_code"] = data["variety"].map({"Finger": 1, "Bulb": 0}).fillna(0)
    data["grade_code"] = data["grade"].map({"Visual Grade A": 2, "Visual Grade B": 1, "Needs Manual Inspection": 0}).fillna(1)
    X = data[["variety_code","grade_code","curcumin","moisture","modal_price"]].copy()
    y = data["modal_price"].astype(float)
    model = RandomForestRegressor(n_estimators=120, random_state=42)
    model.fit(X, y)
    with db() as con:
        latest = con.execute("SELECT modal_price FROM market_prices WHERE variety=? ORDER BY market_date DESC LIMIT 1", (variety,)).fetchone()
        if not latest:
            latest = con.execute("SELECT modal_price FROM market_prices ORDER BY market_date DESC LIMIT 1").fetchone()
    base = float(latest["modal_price"]) if latest else float(y.iloc[-1])
    gc = {"Visual Grade A":2,"Visual Grade B":1,"Needs Manual Inspection":0}.get(visual_grade,1)
    cur = float(curcumin) if curcumin not in (None,"") else 3.0
    moi = float(moisture) if moisture not in (None,"") else 10.0
    # Keep features within plausible training bounds; curcumin/moisture are user/lab inputs.
    row = pd.DataFrame([[1 if variety=="Finger" else 0, gc, cur, moi, base]],
                       columns=X.columns)
    estimate = float(model.predict(row)[0])
    # A displayed range is a simple uncertainty band, not a statistical confidence interval.
    return round(estimate*0.95), round(estimate*1.05), round(estimate), "Demo model: replace sample data with verified historical market records."

@app.route("/")
def index():
    with db() as con:
        total = con.execute("SELECT COUNT(*) FROM assessments").fetchone()[0]
        listings = con.execute("SELECT COUNT(*) FROM listings").fetchone()[0]
        latest = con.execute("SELECT * FROM market_prices ORDER BY market_date DESC LIMIT 1").fetchone()
        recent = con.execute("SELECT * FROM assessments ORDER BY id DESC LIMIT 5").fetchall()
    return render_template("index.html", total=total, listings=listings, latest=latest, recent=recent)

@app.route("/assess", methods=["GET","POST"])
def assess():
    if request.method == "POST":
        name = request.form.get("farmer_name","").strip() or "Farmer"
        variety = request.form.get("variety","Finger")
        curcumin = request.form.get("curcumin","").strip()
        moisture = request.form.get("moisture","").strip()
        file = request.files.get("turmeric_image")
        if not file or not file.filename:
            flash("Please select a turmeric image.", "error")
            return redirect(url_for("assess"))
        ext = file.filename.rsplit(".",1)[-1].lower()
        if ext not in ALLOWED:
            flash("Upload PNG, JPG, JPEG or WEBP only.", "error")
            return redirect(url_for("assess"))
        safe = secure_filename(file.filename)
        filename = datetime.now().strftime("%Y%m%d%H%M%S%f") + "_" + safe
        path = UPLOAD_DIR / filename
        file.save(path)
        try:
            grade, note, yellow_pct = visual_assessment(path)
        except Exception:
            path.unlink(missing_ok=True)
            flash("Could not read that image. Please upload a clear image.", "error")
            return redirect(url_for("assess"))
        try:
            low, high, modal, model_note = price_prediction(variety, grade, curcumin, moisture)
        except Exception as e:
            low, high, modal, model_note = 0, 0, 0, "Prediction unavailable. Check ML dependencies and dataset."
        with db() as con:
            cur = con.execute("""INSERT INTO assessments
              (farmer_name,variety,image_name,visual_grade,visual_note,curcumin,moisture,created_at)
              VALUES(?,?,?,?,?,?,?,?)""",
              (name,variety,filename,grade,note,float(curcumin) if curcumin else None,
               float(moisture) if moisture else None,datetime.now().isoformat(timespec="minutes")))
            assessment_id = cur.lastrowid
        return render_template("assessment_result.html", name=name, variety=variety,
             filename=filename, grade=grade, note=note, yellow_pct=yellow_pct,
             curcumin=curcumin or "Not provided", moisture=moisture or "Not provided",
             low=low, high=high, modal=modal, model_note=model_note, assessment_id=assessment_id)
    return render_template("assess.html")

@app.route("/market")
def market():
    rows = get_market_rows()
    return render_template("market.html", rows=rows)

@app.route("/market/add", methods=["POST"])
def add_market():
    try:
        values = (request.form["market_date"], request.form.get("market","Erode"),
                  request.form["variety"], float(request.form["min_price"]),
                  float(request.form["max_price"]), float(request.form["modal_price"]))
        if values[3] > values[4] or not values[3] <= values[5] <= values[4]:
            raise ValueError("Price values are inconsistent.")
        with db() as con:
            con.execute("INSERT INTO market_prices(market_date,market,variety,min_price,max_price,modal_price) VALUES(?,?,?,?,?,?)", values)
        flash("Market record added.", "success")
    except Exception as exc:
        flash(f"Could not add market record: {exc}", "error")
    return redirect(url_for("market"))

@app.route("/marketplace", methods=["GET","POST"])
def marketplace():
    if request.method == "POST":
        try:
            with db() as con:
                con.execute("""INSERT INTO listings(farmer_name,phone,variety,quantity,expected_price,notes,created_at)
                  VALUES(?,?,?,?,?,?,?)""",
                  (request.form["farmer_name"],request.form["phone"],request.form["variety"],
                   float(request.form["quantity"]),float(request.form["expected_price"]),
                   request.form.get("notes",""),datetime.now().isoformat(timespec="minutes")))
            flash("Your product listing has been published.", "success")
        except Exception as exc:
            flash(f"Could not publish listing: {exc}", "error")
        return redirect(url_for("marketplace"))
    with db() as con:
        listings = con.execute("SELECT * FROM listings ORDER BY id DESC").fetchall()
    return render_template("marketplace.html", listings=listings)

@app.route("/api/chat", methods=["POST"])
def chat():
    question = (request.json or {}).get("message","").strip()
    if not question:
        return jsonify({"reply":"Please type or speak a question."}), 400
    api_key = os.getenv("GEMINI_API_KEY")
    if api_key:
        try:
            from google import genai
            client = genai.Client(api_key=api_key)
            prompt = ("You are a careful agricultural information assistant for turmeric farmers in Erode, Tamil Nadu. "
                      "Reply simply in the user's language (Tamil or English). Never invent live market prices. "
                      "State when information is general guidance and recommend lab testing for curcumin/moisture. "
                      "Question: " + question)
            response = client.models.generate_content(model="gemini-2.5-flash", contents=prompt)
            return jsonify({"reply": response.text or "I could not generate a response."})
        except Exception:
            pass
    q = question.lower()
    if any(word in q for word in ["price","விலை","market"]):
        with db() as con:
            r = con.execute("SELECT * FROM market_prices ORDER BY market_date DESC LIMIT 1").fetchone()
        reply = (f"Latest stored demo record: {r['market']} {r['variety']} modal price ₹{r['modal_price']:,.0f}/quintal on {r['market_date']}. "
                 "This is stored sample data, not a live quote. Verify today's price with the market.")
    elif any(word in q for word in ["curcumin","குர்குமின்"]):
        reply = "Curcumin is a key colouring compound in turmeric. A phone photo cannot measure its percentage reliably; use a laboratory test."
    elif any(word in q for word in ["moisture","ஈரப்பதம்"]):
        reply = "Moisture should be measured with a calibrated moisture meter or laboratory method. Store dried turmeric in a clean, dry, ventilated place."
    else:
        reply = "I can help with turmeric quality, curcumin testing, moisture, storage and Erode market information. Add GEMINI_API_KEY in .env for conversational GenAI answers. (தமிழிலும் கேட்கலாம்.)"
    return jsonify({"reply":reply})

@app.route("/health")
def health():
    return jsonify({"status":"ok","application":"Erode Turmeric AI Assistant"})

if __name__ == "__main__":
    init_db()
    app.run(debug=True, host="127.0.0.1", port=5000)
