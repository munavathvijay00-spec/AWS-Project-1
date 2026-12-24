import unittest, tempfile, os, io
from concurrent.futures import ThreadPoolExecutor
from openpyxl import Workbook
from fastapi.testclient import TestClient
temp=tempfile.TemporaryDirectory()
os.environ['PULSE_DB']=temp.name+'/test.db'
if os.environ.get("PULSE_DYNAMO_TABLE") and not getattr(__import__("sys"), "_pulse_mock", False):
    raise RuntimeError("Unset PULSE_DYNAMO_TABLE before testing or run verify_dynamo.py")
import main
client=TestClient(main.app)
item=dict(text='Terrible delivery',timestamp='2026-12-01T01:00:00+01:00',source='Survey')

class TestAPI(unittest.TestCase):
    def setUp(self):
        with main.closing(main.connect()) as db,db:
            db.execute('delete from feedback')

    def test_concurrent(self):
        with ThreadPoolExecutor(5) as pool:
            results=list(pool.map(lambda _:client.post('/api/feedback',json=item).json(),range(10)))
        self.assertEqual(sum(v['inserted'] for v in results),1)
        self.assertEqual(client.get('/api/report').json()['feedback'][0]['timestamp'],'2026-12-01T00:00:00+00:00')

    def test_atomic(self):
        r=client.post('/api/import?kind=csv',content='source,text,timestamp\na,good,2026-12-01\nb,bad,oops')
        self.assertEqual(r.status_code,422)
        self.assertFalse(client.get('/api/report').json()['feedback'])

    def test_excel(self):
        book=Workbook()
        book.active.append(list(item))
        book.active.append(list(item.values()))
        f=io.BytesIO()
        book.save(f)
        self.assertEqual(client.post('/api/import?kind=xlsx',content=f.getvalue()).json()['inserted'],1)
        self.assertEqual(client.get('/api/report').json()['summary']['status'],'Insufficient data')

    def test_demo(self):
        self.assertEqual(client.post('/api/demo').json()['inserted'],420)
        self.assertEqual(client.post('/api/demo').json()['duplicates'],420)
        self.assertFalse(client.get('/api/report').json()['feedback'])
        r=client.get('/api/report?demo=true').json()
        self.assertEqual(r['summary']['status'],'High')
        self.assertEqual(r['summary']['current'],210)
        self.assertTrue(r['more'])
        stable=client.get('/api/report?demo=true&source=Support%20tickets').json()
        self.assertEqual(stable['summary']['status'],'No alert')

    def test_limits(self):
        self.assertEqual(client.get('/api/report?days=0').status_code,422)
        self.assertEqual(client.post('/api/feedback',json=dict(item,rating=6)).status_code,422)
        self.assertEqual(client.post('/api/import?kind=xlsx',content=b'bad').status_code,422)
        self.assertEqual(client.post('/api/import?kind=csv',content=b'a'*5000001).status_code,413)

    def test_polarity(self):
        for sentence,label in [('Excellent product','Positive'),('I hate this','Negative'),('Order 43','Neutral'),('not good','Negative')]:
            self.assertEqual(main.classify(sentence)[2],label)

    def test_mixed(self):
        from insights import aspects
        self.assertEqual(aspects('Excellent design but horrible support'),
                         {'Quality':'Positive','Support':'Negative'})

    def test_discovery_and_filter(self):
        client.post('/api/demo')
        def report(query=''):
            return client.get('/api/report?demo=true&deep=true'+query).json()['insights']
        data=report()
        self.assertEqual([a['name'] for a in data['aspects'] if a['rising']],['Reliability'])
        self.assertEqual(data,report('&q=unmatched&page=1'))
        self.assertTrue(data['themes'])
        self.assertEqual(data['aspects'][0]['evidence']['source'],'Customer reviews')
        self.assertFalse(any(a['rising'] for a in report('&source=Support%20tickets')['aspects']))
        self.assertEqual(report('&end=2020-01-01')['themes'],[])
        self.assertEqual(client.get('/api/second-opinion/1').status_code,404)

    def test_sparse(self):
        from insights import analyze,discover
        self.assertFalse(discover(['the and','and the','for the']))
        rows=[dict(text='Bad delivery',label='Negative',source='s',timestamp='2026-01-01',id=1)]*10
        self.assertFalse(analyze([[],rows])['aspects'][0]['rising'])

    def test_pipeline(self):
        data='channel,review,date\nSurvey,Great,2026-12-12\nSurvey,Great,2026-12-12'
        url='/api/import?kind=csv'
        self.assertEqual(client.post(url+'&preview=true',content=data).json()['duplicates'],1)
        self.assertFalse(client.get('/api/report').json()['feedback'])
        self.assertEqual(client.post(url,content=data).json()['inserted'],1)
        self.assertEqual(client.post(url,content='bad').status_code,422)
        runs=client.get('/api/runs').json()
        self.assertIn('error',runs[0])
        self.assertEqual(runs[1]['total'],2)
        self.assertEqual(len(client.get('/api/report').json()['feedback']),1)

    def test_watch(self):
        from watch import scan
        with tempfile.TemporaryDirectory() as tmp:
            folder=main.Path(tmp)
            (folder/'good.csv').write_text('source,text,timestamp\nA,Great,2026-01-01')
            (folder/'bad.csv').write_text('abc')
            scan(folder,scan(folder,{}))
            for dest in ['processed','rejected']:
                self.assertEqual(len(list((folder/dest).iterdir())),1)

    def test_studio(self):
        import time,studio
        from unittest.mock import patch
        def wait(job,status):
            for _ in range(90):
                state=client.get('/api/studio').json()
                r=next(r for r in state['jobs'] if r['id']==job)
                if r['status']==status:return r
                time.sleep(.07)
            self.fail(str(r))
        def run():
            return client.post('/api/studio/run?kind=github&target=org/repo&hourly=true').json()['id']
        sample=studio.normalize('github','org/repo',[dict(title='Bad service',created_at='2026-01-01'),{'pull_request':{}}])
        self.assertEqual(len(sample),1)
        apple=studio.normalize('apple','us/123',{'feed':{'entry':[{'updated':{'label':'2026-01-01'},'content':{'label':'great'},'im:rating':{'label':'5'}}]}})
        self.assertEqual(apple[0]['rating'],'5')
        with patch('studio.fetch',side_effect=[ValueError('offline'),sample,sample]),TestClient(main.app):
            job=run()
            self.assertTrue(client.post(f'/api/studio/{job}/pause').is_success)
            wait(job,'paused')
            client.post(f'/api/studio/{job}/resume')
            wait(job,'failed')
            client.post(f'/api/studio/{job}/retry')
            self.assertEqual(wait(job,'complete')['steps'][10]['rows'],1)
            self.assertEqual(wait(run(),'complete')['steps'][10]['rows'],0)
            self.assertEqual(len(client.get('/api/studio').json()['feeds']),1)
            client.post('/api/studio/unsubscribe?kind=github&target=org/repo')
            self.assertFalse(client.get('/api/studio').json()['feeds'])

    def test_full_path(self):
        import time
        with TestClient(main.app) as browser:
            job=browser.post('/api/studio/run?kind=demo').json()['id']
            for _ in range(100):
                state=browser.get('/api/studio').json()
                result=next(r for r in state['jobs'] if r['id']==job)
                if result['status']=='complete': break
                time.sleep(.07)
            self.assertEqual(result['status'],'complete')
            stages=result['steps']
            self.assertEqual(len(stages),15)
            self.assertEqual([stages[i]['rows'] for i in (0,3,4,5,10)],[422,421,1,420,420])
            self.assertEqual(stages[11]['status'],'High')
            self.assertIn('Reliability',stages[12]['hypotheses'])
            self.assertEqual(browser.get(f'/api/audit/{job}').json()[0]['line'],422)
            self.assertEqual(browser.get('/api/report').json()['feedback'],[])
            browser.post(f'/api/resolve/{job}')
            self.assertEqual(browser.get('/api/studio').json()['alerts'][0]['resolved'],1)

    def test_model(self):
        for text,aspect,expected in [('My parcel never arrived','Delivery','Negative'),('Fast delivery, fantastic!','Delivery','Positive'),('Excellent design but horrible support','Support','Negative')]:
            data=client.post('/api/nlp',json={'text':text}).json()
            self.assertEqual(data['aspects'][aspect],expected)
        result=client.post('/api/nlp',json={'text':'my login loop continues'}).json()
        self.assertEqual(result['decision'],'TF-IDF logistic regression')

    def test_github_header(self):
        import studio
        from unittest.mock import patch
        with patch.dict(os.environ,{'GITHUB_TOKEN':'test-only'}),patch('studio.httpx.stream') as stream:
            stream.return_value.__enter__.return_value.iter_bytes.return_value=[b'[]']
            studio.fetch('github','org/repo')
            self.assertEqual(stream.call_args.kwargs['headers']['Authorization'],'Bearer test-only')
            self.assertNotIn('test-only',client.get('/api/nlp').text)

    def test_new_file_to_report(self):
        import time
        with TestClient(main.app) as app:
            raw='source,text,timestamp\nSupport tickets,My parcel never arrived,2026-12-20'
            job=app.post('/api/studio/run?kind=csv',content=raw).json()['id']
            for _ in range(120):
                result=next(j for j in app.get('/api/studio').json()['jobs'] if j['id']==job)
                if result['status']=='complete': break
                time.sleep(.08)
            self.assertEqual(result['status'],'complete')
            r=app.get('/api/report').json()
            self.assertEqual(r['summary']['negative'],1)
            self.assertEqual(r['feedback'][0]['aspects']['Delivery'],'Negative')

    def test_scheduled_live(self):
        import time,studio
        from unittest.mock import patch
        a=dict(source='GitHub issues',product='org/live',text='Wonderful',timestamp='2026-04-01')
        b=dict(a,text='Terrible')
        def wait(count,status='complete'):
            for _ in range(100):
                live=client.get('/api/live').json()
                if mock.call_count==count and live['feeds'][0]['status']==status:return live
                time.sleep(.05)
            self.fail(str(live))
        with patch('studio.fetch',side_effect=[[a],[a],[a,b],ValueError('offline')]) as mock,TestClient(main.app):
            params='kind=github&target=org/live'
            client.post('/api/studio/run?'+params+'&seconds=90')
            self.assertEqual(wait(1)['feeds'][0]['added'],1)
            with main.closing(main.connect()) as db,db:
                db.execute('update feeds set due=0')
            self.assertEqual(wait(2)['feeds'][0]['added'],0)
            client.post('/api/sync?'+params)
            result=wait(3)
            self.assertEqual(len(result['recent']),2)
            self.assertEqual(result['feeds'][0]['added'],1)
            client.post('/api/sync?'+params)
            self.assertEqual(wait(4,'failed')['feeds'][0]['error'],'offline')
            client.post('/api/studio/unsubscribe?'+params)

    def test_redirect_retry(self):
        import studio,httpx
        from unittest.mock import patch
        req=httpx.Request('GET','https://api.github.com/repos/facebook/react/issues')
        dst='https://api.github.com/repositories/10270250/issues'
        from contextlib import closing
        seq=[httpx.ConnectError('Connection refused'),httpx.Response(301,headers={'location':dst},request=req),httpx.Response(200,json=[dict(title='Example',created_at='2026-01-01')],request=req)]
        with patch('studio.httpx.stream',side_effect=[seq[0],closing(seq[1]),closing(seq[2])]) as stream,patch('studio.time.sleep'):
            self.assertEqual(studio.fetch('github','facebook/react')[0]['text'].strip(),'Example')
            self.assertEqual(stream.call_args.args[1],dst)
        with patch('studio.httpx.stream',return_value=closing(httpx.Response(301,headers={'location':'https://other.invalid/'}))):
            with self.assertRaisesRegex(ValueError,'Unexpected'):
                studio.fetch('github','facebook/react')
        with patch('studio.httpx.stream',side_effect=httpx.ConnectError('Connection refused')),patch('studio.time.sleep'):
            with self.assertRaisesRegex(ValueError,'3 attempts'):
                studio.fetch('github','vercel/next.js')

    def test_issue_history(self):
        import time,studio
        from unittest.mock import patch
        def run():
            j=client.post('/api/studio/run?kind=github&target=test/triage').json()['id']
            for _ in range(120):
                job=next(x for x in client.get('/api/studio').json()['jobs'] if x['id']==j)
                if job['status']=='complete':return job
                time.sleep(.05)
            self.fail(str(job))
        item=dict(title='Navigation stuck',body='### Steps\n```bad code```',id=123,created_at='2026-01-01')
        page=[item]+[{'pull_request':{}}]*99
        with patch('studio.read_feed',side_effect=[page,[dict(item,id=124,title='Operation not permitted')],[dict(item,title='Edited title')]]) as calls, TestClient(main.app):
            first=run()
            self.assertEqual(first['steps'][0]['pages'],2)
            self.assertEqual(first['steps'][10]['rows'],2)
            self.assertEqual(first['steps'][13]['rows'],1)
            self.assertEqual(run()['steps'][10]['rows'],0)
            self.assertEqual(calls.call_count,3)
            report=client.get('/api/report').json()
            self.assertEqual(report['summary']['current'],2)
            self.assertTrue(all(x['triage']['severity']=='High' for x in report['feedback']))
            self.assertGreaterEqual(client.get('/api/live').json()['last_minute'],2)

    def test_new_connectors(self):
        import studio,triage
        self.assertEqual(studio.normalize('comments','a/b',[dict(body='Hello',id=1,created_at='2026-01-01')])[0]['external'],1)
        self.assertEqual(studio.normalize('hn','app',{'hits':[dict(comment_text='Hello',created_at='2026-01-01',objectID='42')]})[0]['external'],'42')
        self.assertEqual(triage.assess('No data loss. ```crash```')['severity'],'Unrated')


class TestSNS(unittest.TestCase):
    def test_sns_notification_is_optional_and_publishes(self):
        from unittest.mock import patch, Mock
        from notifications import publish_alert
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop('PULSE_SNS_TOPIC_ARN', None)
            with patch('notifications.boto3.client') as client:
                self.assertFalse(publish_alert(12, 'test alert'))
                client.assert_not_called()
        with patch.dict(os.environ, {'PULSE_SNS_TOPIC_ARN':
                'arn:aws:sns:ap-south-1:317211995080:PulseLensAlerts'}):
            sns=Mock()
            with patch('notifications.boto3.client',return_value=sns):
                self.assertTrue(publish_alert(12,'test alert'))
            sns.publish.assert_called_once_with(
                TopicArn='arn:aws:sns:ap-south-1:317211995080:PulseLensAlerts',
                Subject='PulseLens alert',
                Message='PulseLens created alert for job 12.\n\ntest alert')
