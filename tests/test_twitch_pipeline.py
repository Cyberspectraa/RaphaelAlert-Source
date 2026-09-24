"""Runnable Stage 5 shared-queue integration tests. Synthetic events only."""
import sys
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'raphael'))
import app
from twitch_events import TwitchAlert


class Log:
    def info(self, *args, **kwargs): pass
    def warning(self, *args, **kwargs): pass
    def error(self, *args, **kwargs): pass


class FakeModule:
    def update(self, settings): pass


class Speech(FakeModule):
    def __init__(self):
        self.spoken = []
        self.block_once = False
        self.started = threading.Event()
        self.release = threading.Event()
        self.thread = threading.current_thread()

    def speak(self, text, done, complete):
        self.spoken.append(text)
        self.started.set()
        if self.block_once:
            self.block_once = False
            def waiter():
                self.release.wait(2)
                complete({'success': True}); done()
            threading.Thread(target=waiter, daemon=True).start()
        else:
            complete({'success': True}); done()

    def stop_current(self): self.release.set()


class Audio(FakeModule):
    def play_alert_safe(self): pass


class PipelineTests(unittest.TestCase):
    def pipeline(self, **override):
        settings = {**app.DEFAULTS, 'queue_limit': 2, 'cooldown_seconds': 0,
                    'alert_sound_enabled': False, 'follow_batch_enabled': False,
                    'gift_batch_enabled': False, 'follow_duplicate_cooldown_minutes': 0,
                    'twitch_enabled_follow': True, 'twitch_enabled_cheer': True,
                    'twitch_enabled_redemption': True,
                    'twitch_enabled_rewards': {'42': ['reward-A']}, **override}
        speech = Speech()
        pipeline = app.EventPipeline(settings, app.DeterministicResponseEngine(settings, Log()),
                                     speech, Audio(), Log(), lambda _: None)
        return pipeline, speech, settings

    def test_both_sources_share_one_worker_and_same_queue(self):
        pipeline, speech, settings = self.pipeline()
        speech.block_once = True
        pipeline.enqueue('follow', {'userName': 'TikTokViewer', 'userId': 'tiktok-1', '_raphael_test': True})
        self.assertTrue(speech.started.wait(2))
        self.assertTrue(pipeline.enqueue_twitch(TwitchAlert('follow', '42', 'TwitchViewer'), test=True))
        self.assertEqual(pipeline.jobs.qsize(), 1)
        speech.release.set()
        pipeline.jobs.join()
        self.assertEqual(len(speech.spoken), 2)
        self.assertTrue(any('TwitchViewer' in text for text in speech.spoken))

    def test_disabled_follow_while_waiting_is_skipped(self):
        pipeline, speech, settings = self.pipeline()
        speech.block_once = True
        pipeline.enqueue('follow', {'userName': 'First', 'userId': 'first', '_raphael_test': True})
        self.assertTrue(speech.started.wait(2))
        self.assertTrue(pipeline.enqueue_twitch(TwitchAlert('follow', '42', 'Viewer')))
        settings['twitch_enabled_follow'] = False
        speech.release.set()
        pipeline.jobs.join()
        self.assertEqual(len(speech.spoken), 1)
        self.assertEqual(pipeline.event_stats_snapshot()['suppressed'], 1)

    def test_reward_disabled_while_queued_is_skipped(self):
        pipeline, speech, settings = self.pipeline()
        speech.block_once = True
        pipeline.enqueue('follow', {'userName': 'First', 'userId': 'first', '_raphael_test': True})
        self.assertTrue(speech.started.wait(2))
        alert = TwitchAlert('redemption', '42', 'Viewer', reward_id='reward-A', reward_title='Hydrate')
        self.assertTrue(pipeline.enqueue_twitch(alert))
        settings['twitch_enabled_rewards']['42'].clear()
        speech.release.set()
        pipeline.jobs.join()
        self.assertEqual(len(speech.spoken), 1)

    def test_full_queue_rejects_twitch_without_second_buffer(self):
        pipeline, speech, settings = self.pipeline(queue_limit=1)
        speech.block_once = True
        pipeline.enqueue('follow', {'userName': 'First', 'userId': 'first', '_raphael_test': True})
        self.assertTrue(speech.started.wait(2))
        self.assertTrue(pipeline.enqueue_twitch(TwitchAlert('follow', '42', 'Second')))
        self.assertFalse(pipeline.enqueue_twitch(TwitchAlert('follow', '42', 'Third')))
        self.assertEqual(pipeline.jobs.qsize(), 1)
        self.assertEqual(pipeline.event_stats_snapshot()['dropped'], 1)
        speech.release.set()
        pipeline.jobs.join()
        self.assertEqual(len(speech.spoken), 2)

    def test_synthetic_twitch_not_counted_as_live_activity(self):
        pipeline, speech, settings = self.pipeline()
        before = pipeline.event_stats_snapshot()
        self.assertTrue(pipeline.enqueue_twitch(TwitchAlert('cheer', '42', 'Viewer', count=100), test=True))
        pipeline.jobs.join()
        self.assertEqual(pipeline.event_stats_snapshot(), before)
        self.assertFalse(pipeline.last_spoken_at)

    def test_queue_clear_marks_twitch_job_done_once(self):
        pipeline, speech, settings = self.pipeline()
        speech.block_once = True
        pipeline.enqueue('follow', {'userName': 'First', 'userId': 'first', '_raphael_test': True})
        self.assertTrue(speech.started.wait(2))
        self.assertTrue(pipeline.enqueue_twitch(TwitchAlert('follow', '42', 'Viewer')))
        self.assertEqual(pipeline.clear_pending(), 1)
        speech.release.set()
        pipeline.jobs.join()
        self.assertEqual(len(speech.spoken), 1)
        self.assertEqual(pipeline.jobs.unfinished_tasks, 0)


if __name__ == '__main__': unittest.main()
