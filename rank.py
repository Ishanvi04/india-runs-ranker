import json, csv, os
from datetime import datetime, timezone
from tqdm import tqdm

CANDIDATES_PATH = "data/[PUB] India_runs_data_and_ai_challenge/India_runs_data_and_ai_challenge/candidates.jsonl"
OUTPUT_PATH = "submission.csv"
TOP_N = 100
TODAY = datetime(2026, 6, 8, tzinfo=timezone.utc)

# JD signals — Senior AI Engineer at Redrob
GOOD_TITLES = [
    "ai engineer", "ml engineer", "machine learning engineer", "senior ai",
    "senior ml", "data scientist", "nlp engineer", "research engineer",
    "applied scientist", "backend engineer", "software engineer",
    "data engineer", "senior engineer", "founding engineer",
    "senior machine learning", "senior data scientist", "senior software"
]

BAD_TITLES = [
    "marketing", "sales", "accountant", "graphic designer", "civil engineer",
    "mechanical engineer", "customer support", "content writer", "hr manager",
    "operations manager", "project manager", "business analyst",
    "junior", "intern", "fresher"
]

BLACKLISTED_COMPANIES = [
    "tcs", "tata consultancy", "infosys", "wipro", "accenture",
    "cognizant", "capgemini", "hcl", "tech mahindra"
]

MUST_HAVE_SKILLS = [
    "embeddings", "vector", "retrieval", "ranking", "semantic search",
    "sentence-transformers", "faiss", "pinecone", "weaviate", "qdrant",
    "elasticsearch", "opensearch", "nlp", "llm", "fine-tuning", "rag",
    "transformer", "bert", "pytorch", "tensorflow", "python",
    "recommendation", "search", "information retrieval"
]

NICE_SKILLS = [
    "lora", "qlora", "peft", "xgboost", "learning to rank", "ndcg",
    "a/b testing", "distributed systems", "kafka", "spark", "airflow"
]

def title_score(title):
    t = title.lower()
    for bad in BAD_TITLES:
        if bad in t:
            return 0.0
    for good in GOOD_TITLES:
        if good in t:
            return 1.0
    return 0.4  # neutral/unknown title

def skills_score(skills):
    if not skills:
        return 0.0
    skill_text = " ".join(s.get("name","").lower() for s in skills)
    # weighted: endorsements matter
    skill_map = {s.get("name","").lower(): s for s in skills}
    
    must_hits = 0
    must_weight = 0.0
    for sk in MUST_HAVE_SKILLS:
        if sk in skill_text:
            must_hits += 1
            s = skill_map.get(sk, {})
            endorsements = min(s.get("endorsements", 0), 50) / 50
            proficiency = {"beginner": 0.3, "intermediate": 0.6, "advanced": 1.0}.get(s.get("proficiency",""), 0.5)
            must_weight += (0.5 + 0.3 * proficiency + 0.2 * endorsements)
    
    nice_hits = sum(1 for sk in NICE_SKILLS if sk in skill_text)
    
    must_score = min(must_weight / (len(MUST_HAVE_SKILLS) * 0.8), 1.0)
    nice_score = min(nice_hits / len(NICE_SKILLS), 1.0)
    return 0.8 * must_score + 0.2 * nice_score

def experience_score(years):
    if years is None:
        return 0.3
    if 5 <= years <= 9:
        return 1.0
    elif 4 <= years < 5:
        return 0.8
    elif 9 < years <= 12:
        return 0.7
    elif 3 <= years < 4:
        return 0.5
    elif years > 12:
        return 0.5
    else:
        return 0.2

def behavioral_score(signals):
    if not signals:
        return 0.3
    score = 0.0
    
    # Response rate (most important behavioral signal)
    rr = signals.get("recruiter_response_rate", 0)
    score += 0.35 * rr
    
    # Recency — last active
    last_active = signals.get("last_active_date", "")
    if last_active:
        try:
            la = datetime.fromisoformat(last_active).replace(tzinfo=timezone.utc)
            days_ago = (TODAY - la).days
            if days_ago <= 7:
                recency = 1.0
            elif days_ago <= 30:
                recency = 0.8
            elif days_ago <= 90:
                recency = 0.5
            elif days_ago <= 180:
                recency = 0.2
            else:
                recency = 0.0
            score += 0.25 * recency
        except:
            score += 0.1
    
    # Open to work
    if signals.get("open_to_work_flag", False):
        score += 0.15
    
    # Interview completion rate
    icr = signals.get("interview_completion_rate", 0)
    score += 0.15 * icr
    
    # Notice period — prefer short
    notice = signals.get("notice_period_days", 90)
    if notice <= 30:
        score += 0.10
    elif notice <= 60:
        score += 0.05
    
    return min(score, 1.0)

def career_quality_score(career_history):
    if not career_history:
        return 0.3
    
    score = 0.0
    total_months = 0
    product_months = 0
    
    for job in career_history:
        months = job.get("duration_months", 0) or 0
        company = job.get("company", "").lower()
        industry = job.get("industry", "").lower()
        total_months += months
        
        # Penalize pure consulting
        is_consulting = any(bc in company for bc in BLACKLISTED_COMPANIES)
        if is_consulting:
            continue
        
        # Reward product/tech companies
        good_industries = ["technology", "software", "ai", "saas", "fintech",
                          "edtech", "healthtech", "e-commerce", "startup"]
        if any(g in industry for g in good_industries):
            product_months += months
        else:
            product_months += months * 0.5
    
    if total_months > 0:
        product_ratio = product_months / total_months
        score = 0.4 + 0.6 * product_ratio
    
    return min(score, 1.0)

def honeypot_check(candidate):
    """Flag obviously impossible profiles"""
    profile = candidate.get("profile", {})
    signals = candidate.get("redrob_signals", {})
    years = profile.get("years_of_experience", 0) or 0
    
    # Impossible: very high experience + very young signup
    signup = signals.get("signup_date", "")
    if signup:
        try:
            sd = datetime.fromisoformat(signup).replace(tzinfo=timezone.utc)
            account_age_days = (TODAY - sd).days
            # If claims 15+ years but account is brand new
            if years > 15 and account_age_days < 30:
                return True
        except:
            pass
    
    # Perfect scores on everything — likely synthetic honeypot
    rr = signals.get("recruiter_response_rate", 0)
    icr = signals.get("interview_completion_rate", 0)
    oar = signals.get("offer_acceptance_rate", 0)
    pc = signals.get("profile_completeness_score", 0)
    if rr == 1.0 and icr == 1.0 and oar == 1.0 and pc == 100.0:
        return True
    
    return False

def score_candidate(candidate):
    profile = candidate.get("profile", {})
    title = profile.get("current_title", "") or ""
    years = profile.get("years_of_experience")
    skills = candidate.get("skills", [])
    signals = candidate.get("redrob_signals", {})
    career = candidate.get("career_history", [])
    
    if honeypot_check(candidate):
        return -1.0, "Flagged as honeypot"
    
    ts = title_score(title)
    if ts == 0.0:
        # Hard disqualify on irrelevant titles
        return 0.0, f"{title} — title not relevant to AI/ML engineering role"
    
    ss = skills_score(skills)
    es = experience_score(years)
    bs = behavioral_score(signals)
    cs = career_quality_score(career)
    
    # Weights: title(30) + skills(30) + behavior(20) + experience(12) + career(8)
    final = (0.30 * ts + 0.30 * ss + 0.20 * bs + 0.12 * es + 0.08 * cs)
    
    # Build reasoning string
    skill_names = [s.get("name","") for s in skills if s.get("name")][:4]
    rr = signals.get("recruiter_response_rate", 0)
    reasoning = (f"{title} with {years or '?'} yrs; "
                 f"skills: {', '.join(skill_names[:3])}; "
                 f"response rate {rr:.2f}.")
    
    return round(final, 4), reasoning

def main():
    print("Scoring 100K candidates...")
    results = []
    
    with open(CANDIDATES_PATH, "r") as f:
        for line in tqdm(f, total=100000):
            line = line.strip()
            if not line:
                continue
            try:
                c = json.loads(line)
                cid = c.get("candidate_id", "")
                score, reasoning = score_candidate(c)
                if score > 0:
                    results.append((cid, score, reasoning))
            except:
                continue
    
    print(f"Scored {len(results)} valid candidates. Sorting...")
    results.sort(key=lambda x: (-x[1], x[0]))
    top100 = results[:TOP_N]
    
    with open(OUTPUT_PATH, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["candidate_id", "rank", "score", "reasoning"])
        for rank, (cid, score, reasoning) in enumerate(top100, 1):
            writer.writerow([cid, rank, f"{score:.4f}", reasoning])
    
    print(f"Done! Saved to {OUTPUT_PATH}")
    print("\nTop 5 preview:")
    for i, (cid, score, reasoning) in enumerate(top100[:5], 1):
        print(f"  {i}. {cid} — {score:.4f} — {reasoning}")

if __name__ == "__main__":
    main()
