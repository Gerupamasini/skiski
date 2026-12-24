"""画面の得点表示の読み取り。"""
import cv2
import numpy as np
import pytest

from skiai import ocr


@pytest.mark.parametrize("text,want", [
    ("79point", [79]), ("80P0int", [80]), ("10 78point", [78]), ("８２点", [82]), ("得点：77", [77]), ("85 pts", [85]), ("100点", [100]),
    ("79", []), ("合計 320点", []), ("479point", []), ("100点満点", []), ("8.79点", []), ("ビブ 12", []), ("2026年3月12日", []), ("第2種目", []),
])
def test_only_score_captions_are_picked(text, want):
    assert list(ocr.find_scores([(text, (0, 0, 9, 9))])) == want


@pytest.mark.skipif(not ocr.available(), reason="Windows標準のOCRがない")
def test_windows_ocr_never_returns_wrong_score():
    """読めない数字は候補なしでよいが、違う数字を返してはならない。"""
    def draw(s):
        img = np.full((720, 1280, 3), 200, np.uint8)
        return cv2.putText(img, s, (1040, 680), cv2.FONT_HERSHEY_SIMPLEX, 1.4, (20, 20, 20), 4, cv2.LINE_AA)
    nums = list(range(70, 90))
    *got, blank = [ocr.find_scores(x) for x in ocr.read_lines([draw(f"{n}point") for n in nums] + [draw("")])]
    assert all(list(g) in ([n], []) for n, g in zip(nums, got)) and blank == {}
    assert sum(map(bool, got)) >= 16
    x, y, w, h = got[10][80]
    assert 1000 < x < 1080 and 620 < y < 690 and w > h > 10
