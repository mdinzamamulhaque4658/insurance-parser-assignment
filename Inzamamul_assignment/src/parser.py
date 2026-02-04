import re
import pdfplumber
import json
from groq import Groq

# ⚠️ Put your NEW key here
GROQ_API_KEY = "ENTER KEY HERE"


# -----------------------
# PDF text extraction
# -----------------------
def extract_text_from_pdf(path):
    text = ""
    with pdfplumber.open(path) as pdf:
        for page in pdf.pages:
            t = page.extract_text()
            if t:
                text += t + "\n"
    return text


# -----------------------
# Cleaning
# -----------------------
def clean_text(t):
    t = t.replace("\n", " ")
    t = re.sub(r"\s+", " ", t)
    return t.strip()


# -----------------------
# Helpers
# -----------------------
def find_first_match(patterns, text):
    for p in patterns:
        m = re.search(p, text, re.IGNORECASE)
        if m:
            return m.group(1).strip()
    return None


def clean_amount(x):
    if not x:
        return None
    return re.sub(r"[^\d.]", "", x)


def find_by_keyword_lines(keyword_list, lines):
    for line in lines:
        low = line.lower()
        for kw in keyword_list:
            if kw in low:
                return line.strip()
    return None


# ✅ FIXED – avoid ".", "2", "5" etc
def extract_amount_from_line(line):
    if not line:
        return None
    m = re.search(r"\b([1-9][0-9,]*(?:\.\d+)?)\b", line)
    if m:
        return clean_amount(m.group(1))
    return None


# -----------------------
# Regex patterns (FIXED)
# -----------------------

# ✅ FIXED – minimum length, avoid junk
POLICY_NO_PATTERNS = [
    r"policy\s*(?:number|no)\s*[:\-]?\s*([A-Z0-9\/\-]{6,})"
]

# ✅ FIXED – avoid table headers
INSURED_NAME_PATTERNS = [
    r"(?:insured\s*name|policyholder\s*name)\s*[:\-]?\s*([A-Za-z .]+)"
]


SUM_INSURED_PATTERNS = [
    r"sum\s*insured[:\-]?\s*₹?\s*([0-9,\.]+)",
    r"sum\s*assured[:\-]?\s*₹?\s*([0-9,\.]+)",
]

NET_PREMIUM_PATTERNS = [
    r"\bpremium\s*[:\-]\s*₹?\s*([0-9,]{1,3}(?:,[0-9]{3})*\.\d{2})"
]






GST_PATTERNS = [
    r"cgst.*?[:\-]?\s*₹?\s*([0-9,]{2,}\.\d{2})",
    r"sgst.*?[:\-]?\s*₹?\s*([0-9,]{2,}\.\d{2})"
]


TOTAL_PREMIUM_PATTERNS = [
    r"\btotal\b\s*[:\-]?\s*₹?\s*([0-9,]{2,}\.\d{2})"
]


# ✅ FIXED – full date only
START_DATE_PATTERNS = [
    r"\bfrom\b.*?([0-9]{2}[\/\-][0-9]{2}[\/\-][0-9]{4})"
]

END_DATE_PATTERNS = [
    r"\bto\b[^0-9]*([0-9]{2}[\/\-][0-9]{2}[\/\-][0-9]{4})"
]




# -----------------------
# Groq fallback
# -----------------------
def build_relevant_context(text, missing_fields, window=500):

    lower = text.lower()
    chunks = []

    for field in missing_fields:
        key = field.replace("_", " ")
        idx = lower.find(key)

        if idx != -1:
            start = max(0, idx - window)
            end = min(len(text), idx + window)
            chunks.append(text[start:end])

    if not chunks:
        return text[:1000]

    return "\n".join(chunks)


def groq_fallback_extract(text, missing_fields):

    if not GROQ_API_KEY or "PASTE" in GROQ_API_KEY:
        print("Groq key not set, skipping LLM fallback")
        return {}

    client = Groq(api_key=GROQ_API_KEY)

    context = build_relevant_context(text, missing_fields)

    prompt = f"""
You are given an insurance policy text.

Extract ONLY the following fields:
{missing_fields}

Return strictly a JSON object with only these keys.

Text:
{context}
"""

    try:
        completion = client.chat.completions.create(
            model="llama-3.1-8b-instant",
            messages=[{"role": "user", "content": prompt}],
            temperature=0
        )

        content = completion.choices[0].message.content

        start = content.find("{")
        end = content.rfind("}")
        if start != -1 and end != -1:
            return json.loads(content[start:end+1])
        return {}


    except Exception as e:
        print("Groq fallback failed:", e)
        return {}


# -----------------------
# Main parsing logic
# -----------------------
def looks_like_header(text):
    if not text:
        return False
    bad_words = [
        "abha", "relation", "occupation", "age",
        "policy", "insured", "premium", "gst", "total"
    ]
    t = text.lower()
    hits = sum(1 for w in bad_words if w in t)
    return hits >= 2



def parse_insurance_fields(raw_text):

    text = clean_text(raw_text)
    lines = re.split(r"[.;]", raw_text)

    data = {}

    data["policy_number"] = find_first_match(POLICY_NO_PATTERNS, text)
    name = find_first_match(INSURED_NAME_PATTERNS, text)
    if looks_like_header(name):
        name = None
        data["insured_name"] = name


    sum_insured = find_first_match(SUM_INSURED_PATTERNS, text)
    if not sum_insured:
        line = find_by_keyword_lines(["sum insured", "sum assured"], lines)
        sum_insured = extract_amount_from_line(line)

    val = clean_amount(sum_insured)
    if val and len(val) < 4:
        val = None
        data["sum_insured"] = val


    net_premium = find_first_match(NET_PREMIUM_PATTERNS, text)
    if not net_premium:
        line = find_by_keyword_lines(["premium :"], lines)
        net_premium = extract_amount_from_line(line)

    data["net_premium"] = clean_amount(net_premium)

    gst = find_first_match(GST_PATTERNS, text)
    if not gst:
        line = find_by_keyword_lines(["gst", "tax"], lines)
        gst = extract_amount_from_line(line)

    data["gst_or_tax"] = clean_amount(gst)

    total_premium = find_first_match(TOTAL_PREMIUM_PATTERNS, text)
    if not total_premium:
        line = find_by_keyword_lines(["total premium", "gross premium"], lines)
        total_premium = extract_amount_from_line(line)

    data["total_premium"] = clean_amount(total_premium)

    data["policy_start_date"] = find_first_match(START_DATE_PATTERNS, text)
    data["policy_end_date"] = find_first_match(END_DATE_PATTERNS, text)

    return data


# -----------------------
# Run
# -----------------------
if __name__ == "__main__":

    pdf_path = "sample.pdf"

    raw_text = extract_text_from_pdf(pdf_path)

    result = parse_insurance_fields(raw_text)

    missing = [k for k, v in result.items() if v is None]

    if missing:
        llm_result = groq_fallback_extract(raw_text, missing)

        for k in missing:
            if k in llm_result and llm_result[k]:
                result[k] = llm_result[k]

    for k, v in result.items():
        print(k, ":", v)
