import re
from collections import Counter
from scipy.stats import fisher_exact
from vaderSentiment.vaderSentiment import SentimentIntensityAnalyzer

model = SentimentIntensityAnalyzer()
topics = {
    'Delivery': 'shipping delivery courier package parcel arrived late delayed shipment',
    'Support': 'support agent staff service rude response helpdesk',
    'Reliability': 'loop freezes blank bug bugs crash crashes crashing freezes login lag slow broken error',
    'Pricing': 'payment billed price cost expensive pricing overpriced cheap fee charged refund',
    'Quality': 'quality damaged durable defective material design',
}
terms = {word: name for name, words in topics.items() for word in words.split()}

def classify(text):
    words = re.findall('[a-z]+', text.lower())
    hits = Counter(terms[w] for w in words if w in terms)
    topic = hits.most_common(1)[0][0] if hits else 'Other'
    score = model.polarity_scores(text)['compound']
    return topic, score, 'Negative' if score <= -.05 else 'Positive' if score >= .05 else 'Neutral'

def compare(rows):
    counts = [Counter(), Counter()]
    for r in rows:
        counts[r['recent']][r['label']] += r['n']
    a,b = counts
    m,n = a.total(),b.total()
    x,y = a['Negative'],b['Negative']
    delta = 100*(y/n-x/m) if m and n else None
    status,p = 'Insufficient data',None
    if min(m,n)>=30:
        p = float(fisher_exact([[x,m-x],[y,n-y]]).pvalue)
        status = 'No alert'
        if p < .05 and abs(delta)>=10-1e-9:
            status = 'Improving' if delta<0 else 'High' if delta>=20-1e-9 else 'Watch'
    return dict(previous=m,current=n,before=x,negative=y,positive=b['Positive'],
                change=round(delta,2) if delta is not None else None,p=p,status=status)
