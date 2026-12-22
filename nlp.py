"""Offline English classifier, plus an explicit optional local transformer."""
from pathlib import Path
import os,re
from functools import lru_cache
from sklearn.pipeline import make_pipeline
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from engine import model,terms

ROOT=Path(__file__).parent
def config(key,default=''):
    if key in os.environ:return os.environ[key]
    path=ROOT/'.env'
    if path.exists():
        for line in path.read_text().splitlines():
            name,_,value=line.partition('=')
            if name.strip()==key:return value.strip()
    return default

def status():
    return dict(engine=config('PULSE_NLP','hybrid'),github=bool(config('GITHUB_TOKEN')),
                weights=(ROOT/'roberta/model.safetensors').is_file(),training=len(examples()[0]))

@lru_cache
def examples():
    texts,labels=[],[]
    for line in (ROOT/'training.tsv').read_text().splitlines():
        label,text=line.split('\t')
        texts.append(text)
        labels.append(label)
    return texts,labels

@lru_cache
def fitted():
    return make_pipeline(TfidfVectorizer(ngram_range=(1,2),sublinear_tf=True),
                         LogisticRegression(C=6,max_iter=300)).fit(*examples())

def run(texts,mode=None):
    mode=mode or config('PULSE_NLP','hybrid')
    if not texts:return []
    if mode=='roberta':
        from insights import secondary
        if not status()['weights']:
            raise RuntimeError('RoBERTa weights missing. Run bash enable-model.sh or select hybrid in .env.')
        predictions={}
        for text in dict.fromkeys(texts):
            r=secondary(text)
            label=r['label'].capitalize()
            if label not in ('Positive','Neutral','Negative'):raise ValueError('Unexpected model labels')
            predictions[text]=dict(engine=mode,label=label,score={'Positive':1,'Neutral':0,'Negative':-1}[label]*r['probability'],probability=r['probability'])
        return [predictions[t] for t in texts]
    if mode!='hybrid':raise ValueError('Set PULSE_NLP to hybrid or roberta')
    clf=fitted()
    output=[]
    for text,row in zip(texts,clf.predict_proba(texts)):
        probs=dict(zip(clf.classes_,map(float,row)))
        v=model.polarity_scores(text)['compound']
        score=v
        rule='VADER'
        if abs(v)<.05 and max(probs.values())>=.56 and max(probs,key=probs.get)!='Neutral':
            score=probs['Positive']-probs['Negative']
            rule='TF-IDF logistic regression'
        output.append(dict(engine=mode,label='Negative' if score<=-.05 else 'Positive' if score>=.05 else 'Neutral',
                      score=round(score,4),vader=v,decision=rule,
                      probabilities={str(k):round(p,4) for k,p in probs.items()}))
    return output

def inspect_text(text):
    result=run([text])[0]
    tokens=re.findall('[a-z]+',text.lower())
    result.update(tokens=tokens[:60],topics=sorted({terms[t] for t in tokens if t in terms}))
    return result
