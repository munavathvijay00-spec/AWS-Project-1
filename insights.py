"""Windowed analysis. No writes or external services."""
import re
from collections import Counter
from functools import lru_cache
from threading import Lock
from scipy.stats import fisher_exact
from sklearn.decomposition import NMF
from sklearn.feature_extraction.text import TfidfVectorizer
from engine import classify, terms

actions = {
    'Reliability': 'Compare error logs by release and reproduce the reported failures.',
    'Delivery': 'Check promised and actual delivery times by courier.',
    'Support': 'Compare first response times and reopen rates across queues.',
    'Quality': 'Inspect returns by product batch and defect reason.',
    'Pricing': 'Review recent fee changes and refund cases.',
}

def aspects(text):
    result = {}
    for part in re.split(r'[.!?;]|\b(?:but|although|however|yet|while|and)\b', text, flags=re.I):
        hits = {terms[w] for w in re.findall('[a-z]+',part.lower()) if w in terms}
        if not hits:
            continue
        _,score,label = classify(part.strip())
        if label=="Neutral":
            from nlp import run
            pred=run([part.strip()],mode="hybrid")[0]
            score,label=pred["score"],pred["label"]
        for name in hits:
            if name not in result or abs(score)>abs(result[name][0]):
                result[name] = score,label
    return {k:v[1] for k,v in sorted(result.items())}

def discover(texts):
    if len(set(texts))<3:
        return []
    vec = TfidfVectorizer(stop_words='english',min_df=2,max_features=1200,
                          token_pattern=r'(?u)\b[a-zA-Z]{3,}\b')
    try:
        matrix = vec.fit_transform(texts)
    except ValueError:
        return []
    k = min(5,matrix.shape[1],len(set(texts)),max(1,len(texts)//5))
    nmf = NMF(n_components=k, init='nndsvda',random_state=23,max_iter=500)
    weights = nmf.fit_transform(matrix)
    names = vec.get_feature_names_out()
    labels = weights.argmax(axis=1)
    themes=[]
    for i,component in enumerate(nmf.components_):
        count=int(((labels==i)&(weights[:,i]>0)).sum())
        if count:
            themes.append(dict(words=[str(names[j]) for j in component.argsort()[::-1][:4]
                                      if component[j]>component.max()*.1],count=count))
    return sorted(themes,key=lambda t:-t['count'])

@lru_cache(maxsize=2048)
def cached_aspects(text):
    return aspects(text)

def analyze(windows):
    m,n=map(len,windows)
    counts=[Counter(),Counter()]
    examples={}
    growth=Counter()
    for period,rows in enumerate(windows):
        for row in rows:
            for name,label in cached_aspects(row['text']).items():
                counts[period][name,label]+=1
                if label=='Negative':
                    growth[name,row['source']]+=1 if period else -1
                if period and label=='Negative':
                    examples.setdefault((name,row["source"]),dict(id=row['id'],source=row['source'],
                        text=row['text'][:240],date=row['timestamp'][:10]))
    results=[]
    for name,action in actions.items():
        a,b=(c[name,'Negative'] for c in counts)
        mentions=sum(counts[1][name,k] for k in ['Negative','Neutral','Positive'])
        if not (a or mentions):
            continue
        delta=100*(b/n-a/m) if min(m,n) else None
        p=float(fisher_exact([[a,m-a],[b,n-b]],alternative='less').pvalue) if min(m,n)>=30 else None
        corrected=min(1,p*len(actions)) if p is not None else None
        rising=corrected is not None and corrected<.05 and b>=5 and delta>=5-1e-9
        keys=[key for key in examples if key[0]==name]
        evidence=examples[max(keys,key=growth.get)] if keys else None
        results.append(dict(name=name,previous=a,current=b,positive=counts[1][name,'Positive'],
            mentions=mentions,delta=round(delta,2) if delta is not None else None,
            adjusted_p=corrected,rising=rising,action=action if rising else None,
            evidence=evidence))
    return dict(sizes=[m,n],aspects=sorted(results,key=lambda r:(r['rising'],r['delta'] or 0),reverse=True),
                themes=discover([r['text'] for r in windows[1] if r['label']=='Negative']))

model_lock=Lock()
@lru_cache(maxsize=1)
def local_model():
    from transformers import AutoTokenizer, AutoModelForSequenceClassification
    from pathlib import Path
    folder=Path(__file__).parent/'roberta'
    return (AutoTokenizer.from_pretrained(folder,local_files_only=True),
            AutoModelForSequenceClassification.from_pretrained(folder,local_files_only=True,
                use_safetensors=True).eval())

def secondary(text):
    import torch
    with model_lock, torch.inference_mode():
        tokenizer,model=local_model()
        tokens=tokenizer(text,return_tensors='pt',truncation=True,max_length=512)
        scores=model(**tokens).logits.softmax(dim=-1)[0]
        i=int(scores.argmax())
        return dict(label=model.config.id2label[i],probability=round(float(scores[i]),4))
