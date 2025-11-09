from flask import Flask, request, render_template, redirect, url_for
import os
import re
import pdfplumber

app = Flask(__name__)
UPLOAD_FOLDER = 'uploads'
os.makedirs(UPLOAD_FOLDER, exist_ok=True)

def clean_label(label):
    label = re.sub(r'SFT-\d+.*?–\s*', '', label, flags=re.IGNORECASE)
    label = re.sub(r'\(SFT-\d+.*?\)', '', label, flags=re.IGNORECASE)
    label = re.sub(r'SFT-\d+', '', label, flags=re.IGNORECASE)
    label = re.sub(r'Interest income.*?–\s*', '', label, flags=re.IGNORECASE)
    label = re.sub(r'Sale of listed equity share.*?\)', '', label, flags=re.IGNORECASE)
    label = re.sub(r'Dividend income|Purchase of.*?fund', '', label, flags=re.IGNORECASE)
    label = re.sub(r'\-LES\(M\)', '', label, flags=re.IGNORECASE)
    label = re.sub(r'\(Pur\)', '', label, flags=re.IGNORECASE)
    label = re.sub(r'\(.*?\)', '', label)
    label = re.sub(r'–\s*', '', label)
    label = re.sub(r'^\d+\s+', '', label)
    label = re.sub(r'\d+$', '', label)
    return label.strip()

def extract_ais_data(pdf_path, password=None):
    data = {
        "SFT-015": [],
        "SFT-016(SB)": [],
        "SFT-016(TD)": [],
        "SFT-17-LES(M)": [],
        "SFT-18(Pur)": []
    }
    totals = {key: 0 for key in data}

    try:
        with pdfplumber.open(pdf_path, password=password) as pdf:
            full_text = "\n".join([page.extract_text() or "" for page in pdf.pages])
    except Exception as e:
        return {"error": f"Unable to open PDF: {e}"}, {}

    full_text = full_text.replace('\xa0', ' ').strip()

    section_patterns = {
        "SFT-015": r"SFT-015.*?(?=SFT-016|\Z)",
        "SFT-016(SB)": r"SFT-016.*?Savings.*?(?=SFT-016.*?Term Deposit|SFT-016\(TD\)|SFT-017|\Z)",
        "SFT-016(TD)": r"SFT-016.*?Term Deposit.*?(?=SFT-17|SFT-18|Part B7|\Z)",
        "SFT-17-LES(M)": r"SFT-17.*?Sale of listed equity.*?(?=SFT-18|\Z)",
        "SFT-18(Pur)": r"SFT-18.*?mutual.*?(?=Part B7|\Z)"
    }

    for section, pattern in section_patterns.items():
        match = re.search(pattern, full_text, re.DOTALL | re.IGNORECASE)
        if not match:
            continue
        block = match.group(0)
        lines = block.splitlines()
        seen = set()

        if section == "SFT-016(SB)":
            temp_label = ""
            for i, line in enumerate(lines):
                line = line.strip()
                if "INFORMATION SOURCE" in line and i+1 < len(lines):
                    temp_label = lines[i+1].strip()
                elif "INTEREST AMOUNT" in line and i+1 < len(lines):
                    amt_line = lines[i+1].strip()
                    amt_match = re.search(r'(\d{1,3}(?:,\d{2,3})*(?:\.\d{2})?)', amt_line)
                    if amt_match and temp_label:
                        amount = float(amt_match.group(1).replace(",", ""))
                        label = clean_label(temp_label)
                        key = (label, amount)
                        if key not in seen:
                            data[section].append(key)
                            totals[section] += amount
                            seen.add(key)
            if data[section]:
                continue

        else:
            for line in lines:
                line = line.strip()
                if not line or len(line) < 5:
                    continue
                if section == "SFT-016(TD)" and "savings" in line.lower():
                    continue
                if section == "SFT-17-LES(M)" and re.search(r'\d{2}/\d{2}/\d{4}', line):
                    parts = re.split(r'\s{2,}', line.strip())
                    if len(parts) >= 8:
                        name = clean_label(parts[1].strip())
                        try:
                            amount = float(parts[7].replace(",", ""))
                        except:
                            continue
                        key = (name, amount)
                        if key not in seen:
                            data[section].append(key)
                            totals[section] += amount
                            seen.add(key)
                    continue

                amt_match = re.search(r'(\d{1,3}(?:,\d{2,3})*(?:\.\d{2})?)\s*$', line)
                if amt_match:
                    amount = float(amt_match.group(1).replace(",", ""))
                    label = clean_label(line[:amt_match.start()].strip())
                    if len(label.split()) < 2:
                        continue
                    key = (label, amount)
                    if key not in seen:
                        data[section].append(key)
                        totals[section] += amount
                        seen.add(key)

    return data, totals

@app.route('/', methods=['GET', 'POST'])
def index():
    if request.method == 'POST':
        pdf = request.files['file']
        password = request.form.get('pdf_password')
        if pdf and pdf.filename.endswith('.pdf'):
            filepath = os.path.join(UPLOAD_FOLDER, pdf.filename)
            pdf.save(filepath)
            # redirect to /view/<filename>?password=xxxx
            return redirect(url_for('view_data', filename=pdf.filename, password=password))
    return render_template("index.html")

@app.route('/view/<filename>')
def view_data(filename):
    password = request.args.get('password', '')
    filepath = os.path.join(UPLOAD_FOLDER, filename)
    extracted_data, totals = extract_ais_data(filepath, password)
    if isinstance(extracted_data, dict) and "error" in extracted_data:
        return render_template("index.html", error=extracted_data["error"])
    return render_template("view.html", data=extracted_data, totals=totals)

if __name__ == '__main__':
    app.run(debug=True)