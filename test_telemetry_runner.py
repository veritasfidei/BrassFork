"""Unit tests for the secret Live Telemetry Runner Easter egg (seasonal December + classic modes)."""

import datetime
import os
import random
import unittest

from telemetry_runner import (
    CHRISTMAS_PUNS,
    CLASSIC_PUNS,
    KNIGHT_DUCK_1,
    KNIGHT_DUCK_2,
    KNIGHT_HIT,
    KNIGHT_IDLE,
    KNIGHT_JUMP,
    OBS_CANDY_CANE,
    OBS_DRAGON_1,
    OBS_REINDEER_1,
    OBS_TOWER_SHORT,
    RunnerObstacle,
    SNOWMAN_DUCK_1,
    SNOWMAN_DUCK_2,
    SNOWMAN_HIT,
    SNOWMAN_IDLE,
    SNOWMAN_JUMP,
    TelemetryRunnerEngine,
    is_christmas_season,
    sprite_size,
)


DEC_DATE = lambda: datetime.date(2026, 12, 20)
JULY_DATE = lambda: datetime.date(2026, 7, 4)


class TestTelemetryRunner(unittest.TestCase):
    def test_seasonal_clock_helper(self):
        self.assertTrue(is_christmas_season(datetime.date(2026, 12, 1)))
        self.assertTrue(is_christmas_season(datetime.date(2026, 12, 31)))
        self.assertFalse(is_christmas_season(datetime.date(2026, 1, 1)))
        self.assertFalse(is_christmas_season(datetime.date(2026, 7, 4)))
        self.assertFalse(is_christmas_season(datetime.date(2026, 11, 30)))

    def test_december_mode_snowman_snow_and_christmas_puns(self):
        eng = TelemetryRunnerEngine(rng=random.Random(42), now_fn=DEC_DATE)
        eng.set_viewport(320, 100)
        self.assertEqual(eng.season, "christmas")
        self.assertEqual(eng.state, "dormant")
        self.assertFalse(eng.is_active)
        self.assertEqual(eng.knight_sprite(), SNOWMAN_IDLE)
        self.assertGreater(len(eng.snowflakes), 0)
        self.assertEqual(len(eng.clouds), 0)
        self.assertEqual(len(eng.stars), 0)

        # Verify brass fork pixels exist in snowman sprite
        joined = "".join(SNOWMAN_IDLE)
        self.assertIn("B", joined)
        self.assertIn("b", joined)

        # Pressing an arrow key wakes and starts the run directly
        consumed = eng.handle_arrow_press("right")
        self.assertTrue(consumed)
        self.assertEqual(eng.state, "playing")
        self.assertTrue(eng.is_active)
        self.assertTrue(eng.needs_tick)

        eng.obstacles.clear()
        eng._spawn_cooldown = 99.0
        for _ in range(40):
            eng.step(0.03)
        self.assertGreater(eng.score, 0)
        earned_hi = eng.high_score

        eng.disarm()
        self.assertEqual(eng.state, "dormant")
        self.assertFalse(eng.is_active)
        self.assertEqual(eng.high_score, earned_hi)

    def test_non_december_mode_knight_clouds_stars_and_medieval_obstacles(self):
        eng = TelemetryRunnerEngine(rng=random.Random(42), now_fn=JULY_DATE)
        eng.set_viewport(320, 100)
        self.assertEqual(eng.season, "classic")
        self.assertEqual(eng.knight_sprite(), KNIGHT_IDLE)
        self.assertEqual(len(eng.snowflakes), 0)
        self.assertGreater(len(eng.clouds), 0)
        self.assertGreater(len(eng.stars), 0)

        # Verify brass fork pixels exist in knight sprite
        for pose in (KNIGHT_IDLE, KNIGHT_JUMP, KNIGHT_DUCK_1, KNIGHT_DUCK_2, KNIGHT_HIT):
            joined = "".join(pose)
            self.assertIn("B", joined)
            self.assertIn("b", joined)

        eng.start_run()
        eng.obstacles.clear()
        eng._spawn_cooldown = 0.0
        spawned_kinds = set()
        for _ in range(25):
            eng._spawn_obstacle()
            if eng.obstacles:
                spawned_kinds.add(eng.obstacles[-1].kind)
                eng.obstacles.clear()

        classic_allowed = {"tower_short", "tower_tall", "barrel", "spikes", "anvil", "dragon"}
        self.assertTrue(spawned_kinds.issubset(classic_allowed))
        self.assertGreaterEqual(len(spawned_kinds), 3)

        # Jump / duck / hit sprites should use knight poses
        eng.handle_arrow_press("up")
        eng.step(0.04)
        self.assertEqual(eng.knight_sprite(), KNIGHT_JUMP)

        eng.handle_arrow_press("down")
        for _ in range(15):
            eng.step(0.02)
        self.assertIn(eng.knight_sprite(), (KNIGHT_DUCK_1, KNIGHT_DUCK_2))

    def test_classic_ducking_avoids_dragon_and_ground_tower_collides(self):
        eng = TelemetryRunnerEngine(rng=random.Random(8), now_fn=JULY_DATE)
        eng.set_viewport(320, 100)
        eng.start_run()
        eng._spawn_cooldown = 99.0

        w, h = sprite_size(OBS_DRAGON_1)
        eng.obstacles = [
            RunnerObstacle(
                kind="dragon",
                x=eng.knight_x + 1.0,
                y_from_ground=12.0,
                width=w,
                height=h,
                frames=(OBS_DRAGON_1,),
                is_aerial=True,
            )
        ]
        eng.is_ducking = True
        self.assertFalse(eng._check_collisions())
        eng.is_ducking = False
        self.assertTrue(eng._check_collisions())

        tw, th = sprite_size(OBS_TOWER_SHORT)
        eng.obstacles = [
            RunnerObstacle(
                kind="tower_short",
                x=eng.knight_x + 2.0,
                y_from_ground=0.0,
                width=tw,
                height=th,
                frames=(OBS_TOWER_SHORT,),
                is_aerial=False,
            )
        ]
        eng.step(0.016)
        self.assertEqual(eng.state, "game_over")
        self.assertEqual(eng.knight_sprite(), KNIGHT_HIT)

    def test_jump_and_fast_fall_and_horizontal_movement(self):
        eng = TelemetryRunnerEngine(rng=random.Random(7), now_fn=DEC_DATE)
        eng.set_viewport(320, 100)
        eng.start_run()
        eng._spawn_cooldown = 99.0

        start_x = eng.knight_x
        eng.handle_arrow_press("right")
        for _ in range(10):
            eng.step(0.02)
        eng.handle_arrow_release("right")
        self.assertGreater(eng.knight_x, start_x)

        mid_x = eng.knight_x
        eng.handle_arrow_press("left")
        for _ in range(10):
            eng.step(0.02)
        eng.handle_arrow_release("left")
        self.assertLess(eng.knight_x, mid_x)

        eng.handle_arrow_press("up")
        eng.step(0.04)
        self.assertGreater(eng.knight_y, 2.0)
        self.assertEqual(eng.knight_sprite(), SNOWMAN_JUMP)

        eng.handle_arrow_press("down")
        for _ in range(15):
            eng.step(0.02)
        self.assertEqual(eng.knight_y, 0.0)
        self.assertIn(eng.knight_sprite(), (SNOWMAN_DUCK_1, SNOWMAN_DUCK_2))

    def test_ducking_avoids_head_height_flying_reindeer_while_standing_collides(self):
        eng = TelemetryRunnerEngine(rng=random.Random(1), now_fn=DEC_DATE)
        eng.set_viewport(320, 100)
        eng.start_run()
        eng._spawn_cooldown = 99.0

        w, h = sprite_size(OBS_REINDEER_1)
        reindeer = RunnerObstacle(
            kind="reindeer",
            x=eng.knight_x + 1.0,
            y_from_ground=12.0,
            width=w,
            height=h,
            frames=(OBS_REINDEER_1,),
            is_aerial=True,
        )
        eng.obstacles = [reindeer]

        eng.is_ducking = True
        self.assertFalse(eng._check_collisions())

        eng.is_ducking = False
        self.assertTrue(eng._check_collisions())

    def test_ground_collision_triggers_game_over_and_arrow_restarts(self):
        eng = TelemetryRunnerEngine(rng=random.Random(3), now_fn=DEC_DATE)
        eng.set_viewport(320, 100)
        eng.start_run()
        eng._spawn_cooldown = 99.0

        w, h = sprite_size(OBS_CANDY_CANE)
        eng.obstacles = [
            RunnerObstacle(
                kind="candy_cane",
                x=eng.knight_x + 2.0,
                y_from_ground=0.0,
                width=w,
                height=h,
                frames=(OBS_CANDY_CANE,),
                is_aerial=False,
            )
        ]
        eng.step(0.016)
        self.assertEqual(eng.state, "game_over")
        self.assertEqual(eng.knight_sprite(), SNOWMAN_HIT)

        for _ in range(20):
            eng.step(0.02)
        eng.handle_arrow_press("up")
        self.assertEqual(eng.state, "playing")
        self.assertEqual(eng.score, 0)
        self.assertGreater(eng.knight_vy, 0.0)

    def test_obstacle_clear_awards_bonus_points_and_seasonal_puns(self):
        for date_fn, expected_puns in ((DEC_DATE, CHRISTMAS_PUNS), (JULY_DATE, CLASSIC_PUNS)):
            eng = TelemetryRunnerEngine(rng=random.Random(5), now_fn=date_fn)
            eng.set_viewport(320, 100)
            eng.start_run()
            eng._spawn_cooldown = 999.0
            eng._clears_until_next_pun = 1
            eng._pun_cooldown_sec = 0.0

            w, h = sprite_size(OBS_CANDY_CANE)
            eng.obstacles = [
                RunnerObstacle(
                    kind="candy_cane",
                    x=eng.knight_x - w - 1.0,
                    y_from_ground=0.0,
                    width=w,
                    height=h,
                    frames=(OBS_CANDY_CANE,),
                    is_aerial=False,
                )
            ]
            eng.step(0.02)
            self.assertEqual(eng.obstacles_cleared, 1)
            self.assertEqual(eng.bonus_points, eng.OBSTACLE_CLEAR_BONUS)
            self.assertIsNotNone(eng.active_pun)
            self.assertIn(eng.active_pun.text, expected_puns)
            self.assertGreater(eng._pun_cooldown_sec, 3.0)

    def test_sound_bank_materializes_valid_temp_wavs_and_mute_toggles(self):
        eng = TelemetryRunnerEngine(rng=random.Random(11), now_fn=JULY_DATE)
        for name in ("jump", "start", "milestone", "pun", "hit"):
            wav_bytes = eng.sounds.get_wav(name)
            self.assertIsNotNone(wav_bytes)
            self.assertTrue(wav_bytes.startswith(b"RIFF"))
            self.assertIn(b"WAVE", wav_bytes[:16])
            wav_path = eng.sounds.get_wav_path(name)
            self.assertIsNotNone(wav_path)
            self.assertTrue(os.path.isfile(wav_path))

        self.assertFalse(eng.sounds.muted)
        self.assertTrue(eng.toggle_mute())
        self.assertFalse(eng.toggle_mute())

    def test_progressive_speed_ramp_and_milestone_sound(self):
        eng = TelemetryRunnerEngine(rng=random.Random(99), now_fn=JULY_DATE)
        eng.set_viewport(320, 100)
        eng.start_run()
        eng.obstacles.clear()
        eng._spawn_cooldown = 999.0
        base_speed = eng.speed

        for _ in range(360):
            eng.step(0.04)

        self.assertGreater(eng.speed, base_speed + 40.0)
        self.assertGreaterEqual(eng.score, 100)
        self.assertIn("milestone", eng.last_events)


if __name__ == "__main__":
    unittest.main()
