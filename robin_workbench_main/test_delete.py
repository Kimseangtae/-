import unittest, tempfile
from pathlib import Path
from seed import initialize, row
from core import Store, UserError


class Base(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.root = Path(self.temp.name); initialize(self.root)
        self.out = self.root / 'out'; self.s = Store(self.root, out_root=self.out)

    def tearDown(self):
        self.temp.cleanup()


class DeleteTests(Base):
    def test_delete_removes_one_and_backs_up(self):
        before = len(self.s.read('댓글')); self.s.delete('댓글', 'C011')
        self.assertEqual([r['id'] for r in self.s.read('댓글')].count('C011'), 0); self.assertEqual(len(self.s.read('댓글')), before - 1)
        saved = list((self.root / 'backups' / 'example').glob('*_댓글.csv'))
        self.assertTrue(saved)
        self.assertIn('C011', max(saved, key=lambda p: p.stat().st_mtime).read_text(encoding='utf-8'))  # 삭제 전 상태가 남아 있다

    def test_missing_id_has_fix(self):
        with self.assertRaises(UserError) as e: self.s.delete('댓글', 'C999')
        self.assertIn('해결 방법', str(e.exception)); self.assertEqual(len(self.s.read('댓글')), 11)

    def test_references_found_without_false_matches(self):
        self.assertIn(('메뉴후보', 'M001'), self.s.references('댓글', 'C001'))
        self.s.upsert('댓글', row('댓글', id='C0011', 구분='예시', 원문='[예시] 번호 비슷한 기록'))
        self.s.upsert('메뉴후보', row('메뉴후보', id='M099', 구분='예시', 원문='[예시] 후보', 메뉴='시험', 관련댓글ID='C0011'))
        self.assertNotIn(('메뉴후보', 'M099'), self.s.references('댓글', 'C001'))
        self.assertNotIn(('댓글', 'C001'), self.s.references('댓글', 'C001'))

    def test_delete_works_in_actual_mode_only_on_that_mode(self):
        a = Store(self.root, 'actual', self.out); a.upsert('댓글', row('댓글', id='A1', 구분='실제', 원문='국이 짜요', 날짜='2026-10-01'))
        a.delete('댓글', 'A1'); self.assertEqual(a.read('댓글'), []); self.assertEqual(len(self.s.read('댓글')), 11)


class DeleteUITests(Base):
    def test_delete_button_flow(self):
        import tkinter as tk
        from app import App
        win = tk.Tk(); win.withdraw(); errors = []
        try:
            app = App(win, self.root, self.out); app.show_error = lambda t, m: errors.append(m); win.update()
            app.kind.set('댓글'); app.reload(); app.delete(); self.assertIn('먼저 고르세요', app.status.get() if hasattr(app, 'status') else 'ok')
            app.open_record('댓글', 'C001'); asked = []
            app.ask = lambda title, msg: asked.append(msg) or False
            app.delete(); self.assertIn('메뉴후보 M001', asked[-1]); self.assertEqual(len(app.store().read('댓글')), 11)
            app.ask = lambda title, msg: True; app.delete()
            self.assertEqual(len(app.store().read('댓글')), 10); self.assertFalse(app.tree.exists('C001')); self.assertFalse(errors, errors)
        finally: win.destroy()


if __name__ == '__main__': unittest.main(verbosity=2)
