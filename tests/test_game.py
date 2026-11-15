"""Execute the unchanged sensor state machine with deterministic sensor samples."""
from pathlib import Path
import tempfile
import types
import sys
import unittest
from unittest.mock import patch
import records


class Pin:
    OUT = 1
    IN = 0
    PULL_UP = 2
    def __init__(self, *a, **kw): pass
    def on(self): pass
    def off(self): pass
    def value(self, *a): return 0


class Pixels:
    def __init__(self, *a): pass
    def fill(self, *a): pass
    def write(self): pass
    def __setitem__(self, key, value): pass


class GameTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.path = str(Path(self.folder.name) / 'records.json')
        store = records.Records(self.path)
        self.now = 0
        fake_web = types.SimpleNamespace(WebServer=lambda *a, **kw: types.SimpleNamespace(poll=lambda: None))
        patches = [
            patch.dict(sys.modules, machine=types.SimpleNamespace(Pin=Pin),
                       neopixel=types.SimpleNamespace(NeoPixel=Pixels), web_server=fake_web),
            patch.object(records, 'Records', lambda: store),
            patch.object(records.time, 'ticks_ms', lambda: self.now, create=True),
            patch.object(records.time, 'ticks_diff', lambda a, b: a-b, create=True),
            patch.object(records.time, 'ticks_add', lambda a, b: a+b, create=True),
            patch.object(records.time, 'sleep_ms', self.sleep, create=True),
        ]
        for item in patches:
            item.start()
            self.addCleanup(item.stop)
        source = Path('main.py').read_text()
        prefix, loop = source.split('while True:\n    now = time.ticks_ms()', 1)
        self.ns = {}
        exec(prefix.replace('LOG_ENABLED = True', 'LOG_ENABLED = False'), self.ns)
        self.cap, self.contact = 50, False
        self.ns.update(read_touch=lambda: self.cap, read_hook=lambda: self.contact,
                       update_pixels=lambda *a: None, update_attract=lambda *a: None,
                       draw_dashboard=lambda *a: None)
        self.iteration = compile('for _once in range(1):\n    now = time.ticks_ms()' + loop, '<game>', 'exec')

    def sleep(self, duration):
        self.now += duration

    def samples(self, cap, contact, count):
        self.cap, self.contact = cap, contact
        for _ in range(count):
            exec(self.iteration, self.ns)

    def test_trial_confirms_from_offline_sensor_loop_progress(self):
        ns=self.ns
        feeds=[];confirmations=[]
        ns.update(web=None,ota_watchdog=types.SimpleNamespace(feed=lambda:feeds.append(1)),
                  ota_boot={'phase':'trial'},ota_iterations=0)
        def confirm():
            confirmations.append(1)
            return {'phase':'stable'}
        ns['confirm']=confirm
        self.samples(50,False,1550)
        self.assertEqual(confirmations,[1])
        self.assertEqual(len(feeds),1550)
        self.assertEqual(ns['throws'],0)
        self.assertEqual(ns['ota_boot']['phase'],'stable')

    def test_trial_confirms_between_throws_without_restarting_continuous_session(self):
        ns=self.ns;confirmed=[]
        ns.update(web=None,ota_watchdog=types.SimpleNamespace(feed=lambda:None),
                  ota_boot={'phase':'trial'},ota_iterations=0,
                  history=[False]*30,throws=30,misses=30,
                  confirm=lambda:confirmed.append(1) or {'phase':'stable'})
        for _ in range(1550):
            ns.update(state=ns['IN_FLIGHT'],throw_started=self.now)
            self.samples(50,False,1)
        self.assertEqual(confirmed,[],'never write confirmation during flight')
        ns['state']=ns['HELD'];self.samples(1500,False,1)
        self.assertEqual(confirmed,[1])
        self.assertEqual((ns['throws'],ns['misses']),(30,30))

    def test_update_policy_ignores_all_game_and_sensor_states(self):
        ns=self.ns
        for state in ns['STATE_NAMES']:
            for cap,contact in ((None,True),(842,False),(50,False)):
                ns.update(state=state,last_cap=cap,last_contact=contact,hooked=contact,
                          history=[True]*21,throws=22,hits=21,misses=0)
                self.assertTrue(ns['ota_idle']())
                self.assertTrue(ns['ota_safe']())
        calls=[]
        ns.update(updater=types.SimpleNamespace(phase='ready',poll=lambda safe:calls.append(safe)),
                  ota_config={'bench_mode':False},state=ns['HELD'])
        self.samples(1500,False,1)
        self.assertEqual(calls,[True])

    def test_checkpoint_preserves_resolved_scores_and_excludes_pending_throw(self):
        ns=self.ns;captured={}
        ns.update(history=[True,False],record_history=[True,False],throws=3,hits=1,misses=1,state=ns['IN_FLIGHT'])
        with patch('ota_recovery.atomic_json',lambda path,data:captured.update(data)):
            ns['ota_checkpoint']()
        self.assertEqual(captured['history'],[True,False])
        self.assertEqual(captured['throws'],2)
        self.assertTrue(captured['interrupted_throw'])
        self.assertEqual(ns['throws'],3,'checkpoint must not mutate running scoring')

    def test_update_flushes_log_and_resumes_it_without_changing_game(self):
        ns=self.ns
        class Log:
            text=''
            closed=False
            def write(self,text): self.text+=text
            def flush(self): pass
            def close(self): self.closed=True
        capture=Log();commands=[]
        updater=types.SimpleNamespace(phase='available',poll=lambda safe:None,
                                      command=lambda action,safe:commands.append((action,safe)) or True)
        ns.update(log=capture,log_buf=['old sensor row'],updater=updater,
                  ota_config={'bench_mode':False},last_cap=50,
                  LOG_FILE=str(Path(self.folder.name)/'log.csv'))
        self.assertTrue(ns['ota_command']('check'))
        self.assertEqual(capture.text,'old sensor row\n')
        self.assertTrue(capture.closed)
        self.assertEqual(commands,[('check',True)])
        self.samples(50,False,1)
        self.assertFalse(ns['ota_log_paused'])
        self.assertIsNotNone(ns['log']);ns['log'].close();ns['log']=None
        ns['state']=ns['HELD']
        self.assertTrue(ns['ota_command']('install'))
        self.assertEqual(ns['throws'],0)

    def test_bench_exit_does_not_limit_deployment(self):
        ns=self.ns
        ns.update(ota_bench=True,last_cap=None,last_contact=False,hooked=False)
        self.assertTrue(ns['ota_safe']())
        self.samples(50,False,1)
        self.assertFalse(ns['ota_bench'])
        self.samples(None,False,1)
        self.assertTrue(ns['ota_safe']())

    def test_scoring_identical_with_diagnostics_open_and_closed(self):
        results = []
        for enabled in (False, True):
            ns = self.ns
            ns['reset_game'](flash=False)
            reads = [0, 0]
            def touch():
                reads[0] += 1
                return self.cap
            def contact():
                reads[1] += 1
                return self.contact
            ns.update(read_touch=touch, read_hook=contact)
            def poll():
                if enabled:
                    before = tuple(reads)
                    for _ in range(3): ns['sensor_status']()
                    self.assertEqual(tuple(reads), before)
            ns['web'] = types.SimpleNamespace(poll=poll)
            self.samples(50, False, 25)
            baseline = ns['cap_baseline']
            self.assertEqual(baseline, 50)
            self.samples(1500, False, 12)
            self.assertTrue(ns['sensor_status']()['grabbed'])
            self.assertEqual(ns['sensor_status']()['delta'], 1450)
            self.assertEqual(ns['cap_baseline'], baseline)
            self.samples(50, False, 25)
            self.samples(50, True, 18)
            self.assertTrue(ns['sensor_status']()['hook_contact'])
            self.assertIsNone(ns['sensor_status']()['raw'])
            self.assertIsNone(ns['sensor_status']()['delta'])
            self.samples(50, False, 25)
            self.samples(1500, False, 12)
            self.samples(50, False, 25)
            self.samples(50, False, 155)
            results.append((ns['throws'], ns['hits'], ns['misses'], ns['history'][:]))
        self.assertEqual(results, [(2, 1, 1, [True, False])] * 2)

    def test_finish_only_when_throw_21_resolves_then_undo(self):
        ns = self.ns
        ns.update(history=[True] * 20, hits=20, throws=20, state=ns['HELD'])
        ns['records'].observe(ns['history'])
        self.samples(50, False, 25)
        self.assertEqual(ns['throws'], 21)
        self.assertEqual(ns['state'], ns['IN_FLIGHT'])
        self.assertFalse(ns['web_status']()['complete'])
        self.assertFalse(ns['web_action']('undo'))
        self.samples(50, True, 18)
        self.assertEqual(ns['state'], ns['LANDED'])
        self.assertEqual(ns['history'], [True] * 21)
        self.assertEqual(records.json.loads(Path(self.path).read_text())['best'], 21)
        self.samples(1500, False, 20)
        self.assertEqual(ns['throws'], 21)
        self.assertTrue(ns['web_status']()['complete'])
        self.assertTrue(ns['web_action']('undo'))
        self.assertEqual((ns['throws'], ns['hits'], ns['misses']), (20, 20, 0))
        self.assertEqual(ns['state'], ns['WAIT_RELEASE'])
        self.assertEqual(ns['records'].values, (0, 20))
        self.assertIsNone(ns['last_completed'])
        self.samples(50, False, 25)
        self.assertEqual(records.json.loads(Path(self.path).read_text())['best'], 0)
        self.samples(1500, False, 12)
        self.samples(50, False, 25)
        self.samples(50, False, 155)
        self.assertEqual(ns['state'], ns['WAIT_RESET'])
        self.assertEqual((ns['hits'], ns['misses']), (20, 1))
        self.assertTrue(ns['web_action']('reset'))
        self.assertEqual(ns['records'].values, (20, 20))
        self.assertEqual(ns['history'], [])

    def test_regrab_miss_21_and_gesture_preserves_records(self):
        ns = self.ns
        ns.update(history=[True, False] * 10, hits=10, misses=10, throws=21,
                  throw_started=self.now, state=ns['IN_FLIGHT'])
        self.samples(1500, False, 30)
        self.assertTrue(ns['web_status']()['complete'])
        self.assertEqual((ns['hits'], ns['misses']), (10, 11))
        for _ in range(3):
            self.samples(1500, True, 10)
            self.samples(1500, False, 10)
        self.assertEqual(len(ns['history']),21,'physical taps must not restart')
        self.assertEqual(ns['records'].values, (10, 1))

    def check_continuation(self, final):
        ns = self.ns
        ns['web'] = None  # Continuation works without a browser or Wi-Fi.
        ns.update(history=[True] * 20, hits=20, throws=20, state=ns['HELD'])
        ns['records'].observe(ns['history'])
        self.samples(50, False, 25)
        self.assertEqual(ns['throws'], 21)
        self.assertFalse(ns['web_status']()['complete'])
        if final == 'hit':
            self.samples(50, True, 18)
        elif final == 'regrab':
            self.samples(1500, False, 30)
        else:
            self.samples(50, False, 155)
        self.assertEqual(len(ns['history']), 21)
        completed = ns['last_completed']
        self.assertEqual(len(completed['history']), 21)
        self.assertIsNot(completed['history'], ns['history'])
        best = 21 if final == 'hit' else 20
        self.assertEqual(ns['records'].values, (best, 20 if final != 'hit' else 21))
        if final != 'regrab':
            self.samples(1500, False, 22)
        # For regrab, this is the release of the ring already caught on shot 21.
        self.samples(50, False, 25)
        self.assertEqual((ns['throws'], ns['hits'], ns['misses']), (22, best, 21-best))
        self.assertEqual(ns['state'], ns['IN_FLIGHT'])
        self.assertEqual(len(ns['history']),21)
        self.assertTrue(ns['web_status']()['complete'])
        self.assertEqual(ns['web_status']()['last_completed'], completed)
        self.samples(50, False, 155)
        self.assertEqual((ns['throws'], ns['misses']), (22,22-best))
        self.assertEqual(len(ns['history']),22)
        self.assertFalse(ns['history'][-1])
        self.assertTrue(ns['web_action']('undo'))
        self.assertEqual(ns['throws'],21)
        self.assertEqual(ns['last_completed'], completed)
        self.assertEqual(ns['records'].values[0], best)
        for _ in range(3):
            self.samples(1500, True, 10)
            self.samples(1500, False, 10)
        self.assertEqual(len(ns['history']),21,'triple taps must not clear the session')
        self.assertEqual(ns['last_completed'], completed)
        self.assertTrue(ns['web_action']('reset'))
        self.assertEqual(ns['throws'],0)
        self.assertEqual(ns['history'],[])
        self.assertEqual(ns['records'].values[0], best)

    def test_offline_20_21_22_hit(self):
        self.check_continuation('hit')

    def test_offline_20_21_22_regrab(self):
        self.check_continuation('regrab')

    def test_offline_20_21_22_timeout(self):
        self.check_continuation('timeout')

    def test_undo_completion_restores_previous_archive_and_record_baseline(self):
        ns = self.ns
        prior = dict(hits=10, misses=11, throws=21, history=[True, False] * 10 + [False])
        ns['records'].observe(prior['history'], save=True)
        ns['records'].reset()
        ns.update(last_completed=prior, history=[True] * 20, hits=20, throws=21,
                  state=ns['IN_FLIGHT'], throw_started=self.now)
        self.samples(50, True, 18)
        self.assertEqual(ns['last_completed']['hits'], 21)
        self.assertTrue(ns['web_action']('undo'))
        self.assertEqual(ns['last_completed'], prior)
        self.assertEqual(ns['records'].values, (10, 20))
        self.samples(50, False, 25)
        self.assertEqual(records.json.loads(Path(self.path).read_text())['best'], 10)

    def test_long_session_has_bounded_history_and_correct_undo(self):
        ns=self.ns;ns['web']=None
        for throw in range(1,151):
            ns.update(state=ns['IN_FLIGHT'],throw_started=self.now,throws=throw)
            self.samples(50,False,151)
        self.assertEqual((ns['throws'],ns['hits'],ns['misses']),(150,0,150))
        self.assertEqual(len(ns['history']),128)
        self.assertEqual(len(ns['record_history']),21)
        self.assertEqual(ns['web_status']()['history_start'],22)
        self.assertTrue(ns['web_action']('undo'))
        self.assertEqual((ns['throws'],ns['misses']),(149,149))
        self.assertEqual(ns['web_status']()['history_start'],22)
        self.assertEqual(ns['last_completed']['throws'],21)
        self.assertTrue(ns['ota_safe']())
        ns['web_action']('reset')
        self.assertEqual((ns['throws'],ns['hits'],ns['misses']),(0,0,0))
        self.assertTrue(ns['web_status']()['continuous'])

    def test_bootsel_debounces_resets_and_enters_attract_once_per_press(self):
        ns=self.ns;pressed=[False];calls=[]
        reset=ns['reset_game']
        def tracked(**kwargs):calls.append(kwargs);reset(**kwargs)
        ns.update(read_reset_button=lambda:pressed[0],reset_game=tracked,
                  history=[True,False],throws=2,hits=1,misses=1,state=ns['IN_FLIGHT'])
        ns['records'].observe(ns['history']);before=ns['records'].values
        pressed[0]=True;ns['poll_reset_button'](0)
        ns['poll_reset_button'](30);self.assertEqual(calls,[])
        pressed[0]=False;ns['poll_reset_button'](35)
        pressed[0]=True;ns['poll_reset_button'](40);ns['poll_reset_button'](100)
        self.assertEqual(calls,[{'flash':False,'attract':True}])
        self.assertEqual((ns['throws'],ns['hits'],ns['misses']),(0,0,0))
        self.assertEqual(ns['records'].values,before)
        self.assertEqual(ns['state'],ns['WAIT_RELEASE'])
        self.assertGreaterEqual(self.now-ns['last_activity'],ns['ATTRACT_IDLE_MS'])
        ns['poll_reset_button'](1000);self.assertEqual(len(calls),1)
        pressed[0]=False;ns['poll_reset_button'](1010);ns['poll_reset_button'](1070)
        pressed[0]=True;ns['poll_reset_button'](1080);ns['poll_reset_button'](1140)
        self.assertEqual(len(calls),2)

    def test_bootsel_absent_or_failing_never_stops_scoring(self):
        ns=self.ns;ns['read_reset_button']=None;ns['poll_reset_button'](0)
        def broken():raise OSError('unavailable')
        ns['read_reset_button']=broken;ns['poll_reset_button'](100)
        self.assertIsNone(ns['read_reset_button'])
        self.samples(1500,False,12);self.samples(50,False,25);self.samples(50,False,155)
        self.assertEqual(ns['misses'],1)

    def test_attract_hook_removal_arms_first_throw_without_extra_grab(self):
        ns = self.ns
        for cap in (1500, 50):
            ns['reset_game'](flash=False, attract=True)
            self.samples(None, True, 50)
            self.assertTrue(ns['hooked'])
            self.assertTrue(ns['is_attracting'](self.now))
            self.samples(cap, False, 8)
            self.assertEqual(ns['state'], ns['HELD'])
            self.assertFalse(ns['is_attracting'](self.now))
            self.assertEqual((ns['throws'], ns['hits'], ns['misses']), (0, 0, 0))
            self.samples(50, False, 25)
            self.assertEqual(ns['throws'], 1)
            self.samples(None, True, 25)
            self.assertEqual((ns['throws'], ns['hits'], ns['misses']), (1, 1, 0))

    def test_attract_hook_contact_glitch_does_not_start_game(self):
        ns = self.ns
        ns['reset_game'](flash=False, attract=True)
        self.samples(None, True, 25)
        self.samples(1500, False, 2)
        self.samples(None, True, 25)
        self.assertEqual(ns['state'], ns['WAIT_RELEASE'])
        self.assertTrue(ns['is_attracting'](self.now))
        self.assertEqual(ns['throws'], 0)

    def test_debug_distinguishes_contact_from_hooked_and_reports_miss_path(self):
        ns=self.ns
        self.samples(50,True,5)
        self.assertTrue(ns['sensor_status']()['hook_contact'])
        self.assertFalse(ns['sensor_status']()['hooked'])
        self.samples(50,True,20)
        self.assertTrue(ns['sensor_status']()['hooked'])
        ns['reset_game'](flash=False)
        self.samples(50,False,30);self.samples(1500,False,12)
        self.samples(50,False,25);self.samples(50,False,155)
        result=ns['sensor_status']()['last_resolution']
        self.assertEqual(result['reason'],'MISS - TIMEOUT')
        self.assertGreaterEqual(result['flight_ms'],ns['THROW_TIMEOUT_MS'])

    def test_fast_first_hit_after_attract_counts_once_and_advances_slot(self):
        ns = self.ns
        ns['reset_game'](flash=False, attract=True)
        self.samples(50, False, 25)
        self.samples(1500, False, 12)
        self.assertEqual(ns['state'], ns['HELD'])
        self.samples(50, False, 5)  # Flight shorter than release debounce.
        self.samples(50, True, 25)
        self.assertEqual((ns['throws'], ns['hits'], ns['misses']), (1, 1, 0))
        self.assertEqual(ns['state'], ns['LANDED'])
        self.assertEqual(ns['history'], [True])
        self.assertEqual((ns['hits'] + ns['misses']) % ns['SCORE_PIXELS'], 1)
        self.samples(50, True, 50)
        self.assertEqual((ns['throws'], ns['hits']), (1, 1))
        self.samples(50, False, 35)
        self.samples(1500, False, 12)
        self.samples(50, False, 25)
        self.samples(50, True, 25)
        self.assertEqual((ns['throws'], ns['hits'], ns['misses']), (2, 2, 0))

    def test_hook_after_confirmed_grab_without_release_sample_counts_hit(self):
        ns = self.ns
        ns['state'] = ns['READY']
        self.samples(1500, False, 12)
        self.samples(None, True, 25)
        self.assertEqual((ns['throws'], ns['hits'], ns['misses']), (1, 1, 0))

    def test_idle_hook_does_not_score_or_leave_attract(self):
        ns = self.ns
        for state in (ns['WAIT_RELEASE'], ns['READY']):
            ns['reset_game'](flash=False, attract=True)
            ns['state'] = state
            self.samples(None, True, 50)
            self.assertEqual((ns['throws'], ns['hits'], ns['misses']), (0, 0, 0))
            self.assertTrue(ns['is_attracting'](self.now))
