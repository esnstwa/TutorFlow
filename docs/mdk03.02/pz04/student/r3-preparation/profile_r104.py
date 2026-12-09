"""Локальные измерения фаз стенда Р1 без изменения приложения или исходного стенда."""
import ast,sys,time,json,threading,logging,functools
from pathlib import Path
from contextlib import contextmanager
ROOT=Path(sys.argv[1]).resolve();OUT=Path(sys.argv[2]).resolve()
SOURCE=ROOT/'docs/mdk03.02/pz04/student/r1/diagnose_resources.py'
OUT.mkdir(parents=True,exist_ok=True)
events=[]; warnings=[]; main_thread=threading.get_ident()
@contextmanager
def _r104_span(name):
    start=time.perf_counter_ns()
    try:yield
    finally:events.append(dict(name=name,thread=threading.get_ident(),start_ns=start,end_ns=time.perf_counter_ns()))
def wrap_worker(fn):
    def run():
        with _r104_span('db_worker_total'):return fn()
    return run
class Capture(logging.StreamHandler):
    def emit(self,record):
        if 'Executing ' in record.getMessage():warnings.append(dict(at_ns=time.perf_counter_ns(),message=record.getMessage()))
        super().emit(record)
logging.getLogger('asyncio').addHandler(Capture(sys.stderr))
class Instrument(ast.NodeTransformer):
    in_cycle=False
    def wrapped(self,node,label):
        return ast.copy_location(ast.With(items=[ast.withitem(context_expr=ast.Call(func=ast.Name(id='_r104_span',ctx=ast.Load()),args=[ast.Constant(label)],keywords=[]),optional_vars=None)],body=[node],type_comment=None),node)
    def visit_Assign(self,node):
        if any(isinstance(t,ast.Name) and t.id=='ROOT' for t in node.targets):
            node.value=ast.Call(func=ast.Name(id='Path',ctx=ast.Load()),args=[ast.Constant(str(ROOT))],keywords=[])
        node=self.generic_visit(node)
        if self.in_cycle and any(isinstance(t,ast.Name) and t.id=='upload' for t in node.targets):return self.wrapped(node,'file_module_success')
        if self.in_cycle and any(isinstance(t,ast.Name) and t.id=='result' for t in node.targets):return self.wrapped(node,'await_worker_wall_time')
        return node
    def visit_AsyncFunctionDef(self,node):
        old=self.in_cycle;self.in_cycle=node.name=='cycle';node=self.generic_visit(node);self.in_cycle=old;return node
    def visit_FunctionDef(self,node):
        node=self.generic_visit(node)
        if node.name=='snapshot':node.body=[self.wrapped(ast.copy_location(ast.If(test=ast.Constant(True),body=node.body,orelse=[]),node),'stand_measurement_outside_task')]
        return node
    def visit_With(self,node):
        text=ast.unparse(node.items[0].context_expr) if node.items else ''
        node=self.generic_visit(node)
        if self.in_cycle and text=='Session(engine)':return self.wrapped(node,'stand_db_cleanup_total')
        return node
    def visit_Assert(self,node):
        node=self.generic_visit(node)
        if self.in_cycle:
            text=ast.unparse(node.test)
            if 'path.read_bytes()' in text:return self.wrapped(node,'stand_read_validation')
            if 'uploads.iterdir()' in text:return self.wrapped(node,'stand_directory_validation')
        return node
    def visit_Expr(self,node):
        node=self.generic_visit(node)
        if self.in_cycle:
            text=ast.unparse(node.value)
            for key,label in [('await storage.store_student_attachment','file_module_empty'),('verify_closed()','stand_closed_validation'),('path.unlink()','stand_delete_file'),('db.commit()','stand_db_commit')]:
                if text.startswith(key):return self.wrapped(node,label)
        return node
    def visit_Call(self,node):
        node=self.generic_visit(node)
        if self.in_cycle and isinstance(node.func,ast.Attribute) and node.func.attr=='run_in_executor':
            node.args[1]=ast.Call(func=ast.Name(id='wrap_worker',ctx=ast.Load()),args=[node.args[1]],keywords=[])
        return node
sys.path.insert(0,str(ROOT))
from sqlalchemy import event
from sqlalchemy.orm import Session
commit_starts={}
def before_commit(session):commit_starts[id(session)]=time.perf_counter_ns()
def after_commit(session):
    start=commit_starts.pop(id(session),None)
    if start:events.append(dict(name='sqlalchemy_commit_main' if threading.get_ident()==main_thread else 'sqlalchemy_commit_worker',thread=threading.get_ident(),start_ns=start,end_ns=time.perf_counter_ns()))
event.listen(Session,'before_commit',before_commit);event.listen(Session,'after_commit',after_commit)
tree=Instrument().visit(ast.parse(SOURCE.read_text(encoding='utf-8')));ast.fix_missing_locations(tree)
ns={'__name__':'r104_profile_subject','__file__':str(SOURCE),'_r104_span':_r104_span,'wrap_worker':wrap_worker}
sys.argv=[str(SOURCE),'--out',str(OUT/'resources')]
start=time.perf_counter_ns()
try:
    exec(compile(tree,str(SOURCE),'exec'),ns)
    result=ns['main']()
finally:
    (OUT/'profile.json').write_text(json.dumps(dict(main_thread=main_thread,elapsed_ns=time.perf_counter_ns()-start,events=events,slow_callbacks=warnings),ensure_ascii=False,indent=2),encoding='utf-8')
    event.remove(Session,'before_commit',before_commit);event.remove(Session,'after_commit',after_commit)
raise SystemExit(result)
