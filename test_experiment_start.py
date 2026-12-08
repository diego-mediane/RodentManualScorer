"""Headless regression checks for experiment-relative timestamps."""
import csv
import importlib.util
import os
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

os.environ['QT_QPA_PLATFORM'] = 'offscreen'

import pandas as pd
import cv2
import numpy as np
from PyQt5.QtCore import Qt
from PyQt5.QtGui import QFont, QFontDatabase
from PyQt5.QtWidgets import QApplication


class FakeVideo:
    displayed_frame = 120

    def pause(self):
        pass

    def seek(self, frame):
        self.displayed_frame = frame

    def stop(self):
        pass


app = QApplication([])
QFontDatabase.addApplicationFont('C:/Windows/Fonts/arial.ttf')
app.setFont(QFont('Arial', 10))
base = Path(__file__).resolve().parent


def check(script):
    spec = importlib.util.spec_from_file_location(script.stem, script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.parse_time('-00:01:05.250') == -65.25
    assert module.format_experiment_time(59.9996) == '00:01:00.000'
    window = module.BehaviourScoringApp()
    assert not window.set_start_button.isEnabled()
    window.video_thread = FakeVideo()
    window.video_path = 'mouse.avi'
    window.fps = 10
    window.total_frames = 1000
    window.total_duration = 100
    window.position_slider.setRange(0, 999)
    window.position_slider.setValue(120)
    window.update_experiment_display()
    window.set_start_button.click()
    assert window.experiment_start == 12
    assert window.time_label.text() == '00:00:00.000 / 00:01:28.000'
    assert window.timeline.experiment_start == 12

    # Record real bouts using video coordinates. Only display/export is shifted.
    window.scoring_keys = {'Grooming': int(Qt.Key_G)}
    window.key_states[int(Qt.Key_G)] = {'behaviour': 'Grooming'}
    window.last_key_times[int(Qt.Key_G)] = 17
    window._record_active_bout(int(Qt.Key_G), 20)
    assert window.behaviour_events[0]['duration'] == 3
    window.behaviour_events.append({
        'phase': 'Default Phase', 'behaviour': 'Grooming',
        'start_time': 5, 'end_time': 7, 'duration': 2,
    })
    window.recalculate_statistics()
    window.snapshot_current_session()

    with TemporaryDirectory(dir=base) as tmp:
        tmp = Path(tmp)
        saved = tmp / 'scoring.csv'
        window.write_csv(saved)
        with saved.open(encoding='utf-8-sig', newline='') as handle:
            rows = list(csv.DictReader(handle))
        assert rows[0]['Start Time'] == '00:00:05.000'
        assert rows[0]['End Time'] == '00:00:08.000'
        assert rows[0]['Duration (s)'] == '3.000'
        assert rows[0]['Experiment Start (video s)'] == '12.0'
        assert rows[1]['Start Time'] == '-00:00:07.000'

        errors = []
        with patch.object(module.QMessageBox, 'information'), patch.object(
            module.QMessageBox, 'warning', side_effect=lambda *args: errors.append(args)
        ):
            window.experiment_start = 0
            window.behaviour_events = []
            with patch.object(module.QFileDialog, 'getOpenFileName', return_value=(str(saved), '')):
                window.load_scoring_csv()
            assert not errors, errors
            assert window.experiment_start == 12
            assert window.behaviour_events[0]['start_time'] == 17
            assert window.behaviour_events[1]['start_time'] == 5
            assert window.time_spent['Grooming'] == 5

            # Reloading a shifted CSV twice must not shift it twice.
            with patch.object(module.QFileDialog, 'getOpenFileName', return_value=(str(saved), '')):
                window.load_scoring_csv()
            assert window.behaviour_events[0]['start_time'] == 17

            excel = tmp / 'scoring.xlsx'
            with patch.object(module.QFileDialog, 'getSaveFileName', return_value=(str(excel), '')):
                window.export_excel()
            assert not errors, errors
            detailed = pd.read_excel(excel, sheet_name='Detailed_Events')
            assert detailed.iloc[0]['Start Time'] == '00:00:05.000'
            assert detailed.iloc[0]['Duration (s)'] == 3
            with pd.ExcelFile(excel) as workbook:
                assert workbook.sheet_names == ['Summary', 'Detailed_Events']

            # Reset and session restore retain absolute event coordinates.
            window.snapshot_current_session()
            saved_session = dict(window.sessions[0])
            window.reset_start_button.click()
            assert window.experiment_start == 0
            assert window.behaviour_events[0]['start_time'] == 17
            window.restore_session(saved_session)
            assert window.experiment_start == 12
            window.go_start_button.click()
            assert window.video_thread.displayed_frame == 120
            assert window.empty_session('New')['experiment_start'] == 12

            # A marker can be saved and recovered before any bouts are scored.
            window.behaviour_events = []
            empty = tmp / 'empty.csv'
            window.write_csv(empty)
            window.experiment_start = 0
            with patch.object(module.QFileDialog, 'getOpenFileName', return_value=(str(empty), '')):
                window.load_scoring_csv()
            assert window.experiment_start == 12
            assert window.behaviour_events == []

            # Legacy files store absolute video time, regardless of current zero.
            legacy = tmp / 'legacy.csv'
            legacy.write_text('Phase,Behaviour,Start Time,End Time,Duration (s)\nDefault Phase,Grooming,00:17.000,00:20.000,3\n', encoding='utf-8')
            with patch.object(module.QFileDialog, 'getOpenFileName', return_value=(str(legacy), '')):
                window.load_scoring_csv()
            assert window.experiment_start == 0
            assert window.behaviour_events[0]['start_time'] == 17

            # Reject inconsistent metadata without replacing the current session.
            invalid = tmp / 'invalid.csv'
            invalid.write_text('Behaviour,Start Time,End Time,Experiment Start (video s)\nGrooming,0,1,12\nGrooming,2,3,15\n', encoding='utf-8')
            with patch.object(module.QFileDialog, 'getOpenFileName', return_value=(str(invalid), '')):
                window.load_scoring_csv()
            assert len(errors) == 1
            assert window.behaviour_events[0]['start_time'] == 17

        window.position_slider.setValue(120)
        window.video_thread.displayed_frame = 120
        window.set_start_button.click()
        window.update_experiment_display(17)
        window.show()
        app.processEvents()
        window.grab().save(str(base / (script.stem + '-preview.png')))
        window.reset_scoring_for_new_video()
        assert window.experiment_start == 0
        assert not window.behaviour_events

        # Exercise real loading/seeking and selection against a generated video.
        video = tmp / 'sample.avi'
        writer = cv2.VideoWriter(str(video), cv2.VideoWriter_fourcc(*'MJPG'), 10, (160, 120))
        assert writer.isOpened()
        for index in range(100):
            frame = np.full((120, 160, 3), index * 2, dtype=np.uint8)
            writer.write(frame)
        writer.release()
        window.video_thread = None
        window.load_video(str(video))

        def wait_for_frame(frame):
            deadline = time.monotonic() + 4
            while window.position_slider.value() != frame and time.monotonic() < deadline:
                app.processEvents()
                time.sleep(0.01)
            assert window.position_slider.value() == frame

        window.seek_to_time(3.0, resume=False)
        wait_for_frame(30)
        window.set_start_button.click()
        assert window.experiment_start == 3
        window.seek_to_time(5.0, resume=False)
        wait_for_frame(50)
        assert window.time_label.text() == '00:00:02.000 / 00:00:07.000'
        window.go_start_button.click()
        wait_for_frame(30)
        assert window.time_label.text() == '00:00:00.000 / 00:00:07.000'
        window.autosave_session()
        assert (tmp / 'autosave_rms.csv').exists()
        app.processEvents()
        window.grab().save(str(base / (script.stem + '-preview.png')))
        window.video_thread.stop()
        window.video_thread = None
    window.video_path = ''
    window.close()
    app.removeEventFilter(window)
    print(f'PASS {script.name}: time zero, CSV round-trip, legacy CSV, Excel, sessions, reset, negative times')


for filename in ('VideoTimerWindows.py', 'VideoTimer.py'):
    check(base / filename)
