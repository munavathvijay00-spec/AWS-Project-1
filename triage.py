import re
import html

def clean(text):
    text=re.sub(r'(?s)<!--.*?-->|~~~.*?~~~|```.*?```',' ',text)
    text=re.sub(r'(?im)^#{1,6}\s+.*$',' ',text)
    text=re.sub(r'(?i)https?://\S+|<[^>]{1,200}>|`',' ',text)
    return ' '.join(html.unescape(text).split())

rules=[
 ('Data loss','Critical',r'data loss|lost (?:all )?(?:my )?data|deleted all|corrupt(?:ed|s) files'),
 ('Availability','Critical',r'production outage|service unavailable|down for everyone|cannot start'),
 ('Crash or hang','High',r'crash(?:ing|es|ed)?|hangs?|hung|stuck|freez(?:es|ing)|blocks? .*until .*restart'),
 ('Access failure','High',r'eperm|permission denied|operation not permitted|cannot log in|locked out'),
 ('Billing','High',r'charged twice|duplicate payment|double charged'),
 ('Build failure','High',r'build failed|compilation failed|fails? to compile'),
 ('Performance','Medium',r'slow|latency|timeout|times? out|memory leak'),
 ('Functional defect','Medium',r'bug|does not|fails? to|broken|not working|regression|error'),
 ('Feature request','Low',r'feature request|please add|would like|enhancement')]
def assess(text):
    t=clean(text).lower()
    for category,level,pattern in rules:
        for match in re.finditer(r'\b(?:'+pattern+r')\b',t):
            if re.search(r'\b(no|never|without|no longer|fixed|prevent|prevents) (?:a |the )?$',t[:match.start()]):
                continue
            return dict(category=category,severity=level,evidence=match.group())
    return dict(category='Unclassified',severity='Unrated',evidence='')
