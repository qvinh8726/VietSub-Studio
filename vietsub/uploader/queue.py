"""Durable, failure-isolated publication queue with an irreversible-submit checkpoint."""
import copy
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import sqlite3
import tempfile
from threading import Event, RLock, Thread
import time
import uuid

from vietsub import manifest, redaction, storage
from vietsub.core import fsio, jobstore

MAX_QUEUE_BYTES = 8 * 1024 * 1024
#: The kind of the upload jobs in the job store, and the meta key with the SHA-256 of the
#: last upload_queue.json that was imported.
STORE_KIND = 'upload'
LEGACY_MARKER = 'upload.legacy_queue_sha256'
TERMINAL = {'success', 'error', 'needs_verification', 'cancelled', 'uncertain'}
ACTIVE = {'queued', 'scheduled', 'running', 'awaiting_user_submit'}
UPLOAD_MODES = {'auto', 'assisted'}
UPLOAD_STEPS = {'open_studio', 'check_session', 'upload_file', 'fill_metadata', 'set_visibility', 'submit', 'confirm'}


def metadata(value):
    if not isinstance(value, dict) or set(value) - {'title','description','hashtags'}:
        raise ValueError('Metadata cần title, description và hashtags.')
    result = {}
    for key, limit in (('title',120),('description',5000)):
        text = value.get(key,'')
        if not isinstance(text,str) or len(text)>limit or any(ord(c)<32 and c not in '\n\t' for c in text):
            raise ValueError(f'{key} không hợp lệ hoặc quá dài.')
        result[key]=text.strip()
    if not result['title']:
        raise ValueError('Cần tiêu đề video trước khi xếp lịch đăng.')
    tags=value.get('hashtags',[])
    if not isinstance(tags,list) or len(tags)>30 or any(not isinstance(t,str) or not re.fullmatch(r'#[\w]{1,80}',t) for t in tags):
        raise ValueError('Hashtag cần mảng tối đa30 chuỗi #không_dấu_cách.')
    result['hashtags']=list(dict.fromkeys(tags))
    return result


def schedule_time(value, now=None):
    if value is None or value=='': return None
    if not isinstance(value,str) or len(value)>80: raise ValueError('Lịch đăng phải là ISO8601 có múi giờ.')
    try:
        dt=datetime.fromisoformat(value.replace('Z','+00:00'))
        if dt.tzinfo is None or dt.utcoffset() is None: raise ValueError()
        stamp=dt.timestamp()
    except (ValueError, OverflowError):
        raise ValueError('Lịch đăng cần ngày giờ hợp lệ kèm UTC offset, ví dụ +07:00.') from None
    now=time.time() if now is None else now
    if not now-60<=stamp<=now+366*86400: raise ValueError('Lịch đăng phải trong vòng366 ngày và không nằm trong quá khứ.')
    return stamp


def atomic_json(path,value):
    path=Path(path)
    # newline=None keeps the platform line endings of the previous text-mode writer.
    fsio.write_json_atomic(path,value,newline=None,prefix=path.name+'.',guard=manifest._safe_path)


class UploadQueue:
    """The queue of one uploader root, saved in the job store (kind "upload").

    ``path`` is where v2.1 kept the queue as JSON: such a file is imported once and kept
    as a backup. ``store_path`` is the job database; by default it sits beside ``path``.
    The database is opened for each load or save and closed again, so the queue never
    holds a file handle between operations.
    """

    def __init__(self,path,executor,*,on_finish=None,clock=time.time,store_path=None):
        self.path=Path(path); self.executor=executor; self.on_finish=on_finish; self.clock=clock
        self.lock=RLock(); self.wake=Event();self.stop=Event();self.worker=None;self.events={};self.confirm_events={}
        self._last_persist_at=0.0
        self.store_path=Path(store_path) if store_path is not None else self.path.with_suffix('.sqlite3')
        self.jobs=[];self._load();self._cleanup_orphan_snapshots()

    def _read_legacy_file(self):
        """(raw bytes, jobs) of the v2.1 JSON queue; a file that cannot be trusted raises and stays as it is."""
        if self.path.stat().st_size>8*1024*1024:raise ValueError('Upload queue quá lớn; giữ nguyên để khôi phục.')
        raw=self.path.read_bytes()
        try: value=json.loads(raw.decode('utf-8-sig'))
        except (ValueError,UnicodeError,RecursionError):raise ValueError('Upload queue JSON hỏng; không ghi đè.') from None
        if not isinstance(value,dict) or type(value.get('version')) is not int or value['version']!=1 or not isinstance(value.get('jobs'),list):
            raise ValueError('Upload queue schema không hỗ trợ; không ghi đè.')
        return raw,value['jobs']

    @staticmethod
    def _checked(jobs):
        """Records that pass the checks every saved queue must pass, with defaults for newer fields."""
        if len(jobs)>500:raise ValueError('Upload queue vượt500 bản ghi.')
        seen=set()
        for job in jobs:
            if (not isinstance(job,dict) or not isinstance(job.get('id'),str) or not re.fullmatch('[0-9a-f]{32}',job['id'])
                    or job['id'] in seen or job.get('status') not in TERMINAL|ACTIVE):
                raise ValueError('Upload queue record không hợp lệ; giữ nguyên dữ liệu.')
            seen.add(job['id'])
            metadata(job.get('metadata'))
            if not isinstance(job.get('video'),str) or not isinstance(job.get('profile_id'),str):raise ValueError('Queue thiếu video/profile.')
            scheduled=job.get('scheduled_at')
            if scheduled is not None and (type(scheduled) not in (int,float) or not math.isfinite(scheduled)):
                raise ValueError('Queue schedule không hợp lệ.')
            job.setdefault('upload_mode','auto')
            job.setdefault('debug_mode',False)
            job.setdefault('step','')
            job.setdefault('failed_step','')
            job.setdefault('trace_path','')
            job.setdefault('awaiting_deadline',None)
        return jobs

    @staticmethod
    def _records(jobs):
        """Jobs as (id, status, payload, creation time) for the job store."""
        for job in jobs:
            created=job.get('created_at')
            yield job['id'],job['status'],job,created if type(created) in (int,float) and math.isfinite(created) else None

    def _import_legacy_file(self,store):
        """Move a v2.1 upload_queue.json into the store once, then keep it under another name."""
        if not self.path.exists():return
        raw,legacy=self._read_legacy_file()
        digest=hashlib.sha256(raw).hexdigest()
        if store.get_meta(LEGACY_MARKER)!=digest:
            stored=store.list_jobs(STORE_KIND,by_insertion=True)
            merged=jobstore.merge_legacy_jobs(stored,self._records(self._checked(legacy)))
            if len(merged)>500:raise ValueError('Upload queue vượt500 bản ghi.')
            store.replace_jobs(STORE_KIND,merged,meta={LEGACY_MARKER:digest})
        backup=self.path.with_name(self.path.name+'.migrated')
        if backup.exists():
            backup=self.path.with_name(f'{self.path.name}.migrated-{int(time.time())}-{uuid.uuid4().hex[:8]}')
        try:os.replace(self.path,backup)
        except OSError:pass  # the marker stored with the jobs keeps this file from being imported again

    @staticmethod
    def _mark_interrupted(job):
        """A job that was running when the app closed is never run again on its own."""
        was_awaiting=job['status']=='awaiting_user_submit'
        uncertain=bool(job.get('commit_attempted') or was_awaiting)
        job.update(
            status='uncertain' if uncertain else 'error',
            phase='interrupted',
            commit_attempted=uncertain,
            awaiting_deadline=None,
            error='App đã đóng khi đang chờ bấm Đăng thủ công. Kiểm tra nền tảng trước khi thử lại; không tự đăng lại.'
            if was_awaiting else 'App đã đóng khi upload. Kiểm tra nền tảng trước khi thử lại; không tự đăng lại.',
        )

    def _load(self):
        manifest._safe_path(str(self.path));manifest._safe_path(str(self.store_path))
        try:store=jobstore.JobStore(self.store_path)
        except (sqlite3.Error,RuntimeError) as error:
            raise RuntimeError(f'Không mở được kho tác vụ Publish Hub ({self.store_path.name}): {error}') from None
        with store:
            self._import_legacy_file(store)
            jobs=self._checked([record.payload for record in store.list_jobs(STORE_KIND,by_insertion=True)])
        interrupted=[job for job in jobs if job['status'] in {'running','awaiting_user_submit'}]
        for job in interrupted:self._mark_interrupted(job)
        self.jobs=jobs
        self.events={job['id']:Event() for job in self.jobs}
        self.confirm_events={job['id']:Event() for job in self.jobs}
        if interrupted:
            self._persist(self.jobs)

    def _cleanup_orphan_snapshots(self):
        private_root=self.path.parent/'input-snapshots'
        try:
            manifest._safe_path(str(private_root))
        except (OSError,ValueError):
            return
        if not private_root.is_dir():
            return
        with self.lock:
            active_ids={job['id'] for job in self.jobs if job['status'] in ACTIVE}
        for entry in list(private_root.iterdir()):
            if entry.is_symlink() or (os.lstat(entry).st_file_attributes if os.name=='nt' else 0) & 0x400:
                continue
            prefix=entry.name.split('-',1)[0]
            if not re.fullmatch(r'[0-9a-f]{32}',prefix) or prefix in active_ids:
                continue
            try:
                if entry.is_dir():
                    shutil.rmtree(entry,ignore_errors=True)
                elif entry.is_file():
                    entry.unlink(missing_ok=True)
            except OSError:
                pass

    def _persist(self,jobs):
        """Save the whole queue in one transaction; only records that changed are written."""
        payload={'version':1,'jobs':jobs}
        raw=json.dumps(payload,ensure_ascii=False,indent=2,allow_nan=False).encode('utf-8')
        if len(raw) > MAX_QUEUE_BYTES:
            raise ValueError('Upload queue vượt giới hạn8MiB; không nhận thêm dữ liệu để giữ khả năng mở lại.')
        try:
            with jobstore.JobStore(self.store_path) as store:
                store.replace_jobs(STORE_KIND,self._records(jobs))
        except (sqlite3.Error,RuntimeError) as error:
            # Callers treat a failed save like a failed file write: nothing may be published after it.
            raise OSError(f'Không ghi được kho tác vụ Publish Hub: {error}') from error
        self._last_persist_at=time.monotonic()

    def _remove_job_artifacts(self, job_ids):
        artifacts_root = self.path.parent / 'artifacts'
        try:
            manifest._safe_path(str(artifacts_root))
        except (OSError, ValueError):
            return
        if not artifacts_root.is_dir():
            return
        for jid in job_ids:
            if not isinstance(jid, str) or not re.fullmatch(r'[0-9a-f]{32}', jid):
                continue
            target = artifacts_root / jid
            try:
                manifest._safe_path(str(target))
                if target.is_dir() and not target.is_symlink():
                    shutil.rmtree(target, ignore_errors=True)
            except (OSError, ValueError):
                pass

    def clear_finished(self, *, include_uncertain=False):
        removable_states = set(TERMINAL) if include_uncertain else (set(TERMINAL) - {'uncertain'})
        removed_ids = []
        with self.lock:
            kept = []
            for job in self.jobs:
                if job['status'] in removable_states:
                    removed_ids.append(job['id'])
                else:
                    kept.append(job)
            if removed_ids:
                self._persist(kept)
                self.jobs = kept
                for jid in removed_ids:
                    self.events.pop(jid, None)
                    self.confirm_events.pop(jid, None)
            remaining = len(self.jobs)
        if removed_ids:
            self._remove_job_artifacts(removed_ids)
        return {'deleted': len(removed_ids), 'remaining': remaining}

    @staticmethod
    def publication_key(source,profile_id,meta,visibility):
        value={'video':storage.canonical(source['video']),'profile_id':profile_id,
               'metadata':meta,'visibility':visibility}
        return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False).encode('utf-8')).hexdigest()

    def snapshot(self):
        with self.lock:return copy.deepcopy(self.jobs)

    def get(self,identifier):
        with self.lock:
            job=next((j for j in self.jobs if j['id']==identifier),None)
            if not job:raise KeyError('Không tìm thấy upload job.')
            return copy.deepcopy(job)

    def confirm_event(self,identifier):
        with self.lock:
            return self.confirm_events.setdefault(identifier,Event())

    def _update(self,identifier,*,durable=True,**fields):
        with self.lock:
            if durable or (time.monotonic() - self._last_persist_at) >= 2.0:
                candidate=copy.deepcopy(self.jobs)
                job=next(j for j in candidate if j['id']==identifier);job.update(fields,updated_at=self.clock())
                self._persist(candidate);self.jobs=candidate
            else:
                job=next(j for j in self.jobs if j['id']==identifier)
                job.update(fields,updated_at=self.clock())

    def submit(self,source,profiles,meta,visibility,scheduled,request_id,*,upload_mode='auto',debug_mode=False):
        if not isinstance(request_id,str) or not re.fullmatch(r'[A-Za-z0-9_-]{8,100}',request_id):raise ValueError('Cần request_id ổn định để chống đăng trùng.')
        if upload_mode not in UPLOAD_MODES:raise ValueError('upload_mode chỉ hỗ trợ auto hoặc assisted.')
        if type(debug_mode) is not bool:raise ValueError('debug_mode phải là boolean.')
        meta=metadata(meta)
        if not profiles or len(profiles)>30:raise ValueError('Chọn1–30 tài khoản.')
        from .adapters import UploadError, validate_platform_metadata
        for profile in profiles:
            try:
                validate_platform_metadata(profile['platform'], meta, visibility=visibility)
            except UploadError as error:
                raise ValueError(str(error)) from None
        if not storage.safe_regular(source['video']):raise ValueError('Video không còn khả dụng.')
        info=os.stat(source['video'])
        canonical={**source,'profiles':[p['id'] for p in profiles],'metadata':meta,'visibility':visibility,
                   'scheduled_at':scheduled,'upload_mode':upload_mode,'debug_mode':debug_mode}
        fingerprint=hashlib.sha256(json.dumps(canonical,sort_keys=True,ensure_ascii=False).encode('utf-8')).hexdigest()
        pruned_ids=[]
        with self.lock:
            prior=[j for j in self.jobs if j.get('request_id')==request_id]
            if prior:
                if any(j['request_fingerprint']!=fingerprint for j in prior):raise ValueError('request_id đã dùng cho nội dung khác.')
                return copy.deepcopy(prior)
            if self.stop.is_set():raise RuntimeError('Uploader đang đóng.')
            for profile in profiles:
                publication=self.publication_key(source,profile['id'],meta,visibility)
                duplicate=next((job for job in self.jobs if job['profile_id']==profile['id']
                                 and self.publication_key(job,job['profile_id'],job['metadata'],job['visibility'])==publication
                                 and job['status'] in ACTIVE|{'success','uncertain'}),None)
                if duplicate:raise ValueError('Nội dung và tài khoản này đã có job chờ/đăng/thành công hoặc chưa rõ kết quả; không tạo bản đăng trùng.')
            working_jobs = list(self.jobs)
            if len(working_jobs) + len(profiles) > 500:
                need = len(working_jobs) + len(profiles) - 500
                prunable = {'success', 'error', 'cancelled', 'needs_verification'}
                kept = []
                for existing in working_jobs:
                    if need > 0 and existing['status'] in prunable:
                        pruned_ids.append(existing['id'])
                        need -= 1
                    else:
                        kept.append(existing)
                working_jobs = kept
            if len(working_jobs) + len(profiles) > 500:
                raise RuntimeError('Upload history đạt giới hạn 500 tác vụ đang hoạt động hoặc chưa rõ kết quả; hãy xử lý/xóa lịch sử kết thúc.')
            records=[]
            for profile in profiles:
                records.append({'id':uuid.uuid4().hex,'profile_id':profile['id'],'platform':profile['platform'],
                    'job_id':source.get('job_id',''),'media_id':source.get('media_id',''),'video':source['video'],
                    'video_size':info.st_size,'video_mtime_ns':info.st_mtime_ns,'metadata':copy.deepcopy(meta),'visibility':visibility,
                    'upload_mode':upload_mode,'debug_mode':debug_mode,'step':'','failed_step':'','trace_path':'','awaiting_deadline':None,
                    'scheduled_at':scheduled,'status':'scheduled' if scheduled and scheduled>self.clock() else 'queued',
                    'phase':'waiting','percent':0,'error':'','result_url':'','screenshot_path':'','commit_attempted':False,
                    'created_at':self.clock(),'request_id':request_id,'request_fingerprint':fingerprint})
            self._persist([*working_jobs,*records])
            self.jobs=[*working_jobs,*records]
            for jid in pruned_ids:
                self.events.pop(jid,None)
                self.confirm_events.pop(jid,None)
            for record in records:
                self.events[record['id']]=Event()
                self.confirm_events[record['id']]=Event()
        if pruned_ids:
            self._remove_job_artifacts(pruned_ids)
        self.start();self.wake.set();return copy.deepcopy(records)

    def start(self):
        with self.lock:
            if self.stop.is_set():return
            if self.worker is None or not self.worker.is_alive():
                self.worker=Thread(target=self._loop,name='uploader-queue',daemon=True);self.worker.start()

    def active(self,job_id):
        with self.lock:return any(j.get('job_id')==job_id and j['status'] in ACTIVE for j in self.jobs)

    def profile_active(self,profile_id):
        with self.lock:return any(j['profile_id']==profile_id and j['status'] in ACTIVE for j in self.jobs)

    def protected_paths(self):
        with self.lock:return {storage.canonical(j['video']) for j in self.jobs if j['status'] in ACTIVE}

    def cancel(self,identifier):
        with self.lock:
            job=self.get(identifier)
            if job['status'] in {'queued','scheduled'}:
                self._update(identifier,status='cancelled',phase='cancelled',awaiting_deadline=None)
            self.events.setdefault(identifier,Event()).set()
        self.wake.set();return self.get(identifier)

    def confirm_submitted(self,identifier):
        with self.lock:
            job=self.get(identifier)
            if job['status']!='awaiting_user_submit':
                raise ValueError('Chỉ có thể xác nhận đã đăng khi tác vụ đang chờ bạn bấm Đăng thủ công.')
            self.confirm_events.setdefault(identifier,Event()).set()
            return self.get(identifier)

    def retry(self,identifier,*,confirm_uncertain=False):
        with self.lock:
            job=self.get(identifier)
            if job['status'] not in {'error','cancelled','needs_verification','uncertain'}:raise ValueError('Chỉ thử lại job lỗi/huỷ/xác minh/chưa rõ kết quả.')
            if job.get('commit_attempted') and not confirm_uncertain:raise ValueError('Có thể video đã đăng. Xác nhận đã kiểm tra nền tảng trước khi thử lại.')
            if self.profile_active(job['profile_id']):raise RuntimeError('Tài khoản còn job đang chờ/chạy.')
            publication=self.publication_key(job,job['profile_id'],job['metadata'],job['visibility'])
            if any(other['id']!=identifier and other['status'] in ACTIVE|{'success','uncertain'}
                   and self.publication_key(other,other['profile_id'],other['metadata'],other['visibility'])==publication
                   for other in self.jobs):
                raise ValueError('Nội dung này đã được đăng hoặc có job chưa rõ kết quả; không retry bản cũ trùng lặp.')
            old_shot = job.get('screenshot_path') or ''
            self._update(identifier,status='queued',phase='waiting',step='',failed_step='',scheduled_at=None,error='',percent=0,
                         commit_attempted=False,screenshot_path='',trace_path='',awaiting_deadline=None,result_url='',message='',
                         started_at=None,finished_at=None)
            self.events[identifier]=Event()
            self.confirm_events[identifier]=Event()
        if old_shot:
            try:
                expected_dir = (self.path.parent / 'artifacts' / identifier).resolve()
                if storage.safe_regular(old_shot):
                    Path(old_shot).resolve().relative_to(expected_dir)
                    Path(old_shot).unlink(missing_ok=True)
            except (OSError, ValueError):
                pass
        self.start();self.wake.set();return self.get(identifier)

    def _execute(self,job):
        identifier=job['id'];cancel=self.events.setdefault(identifier,Event())
        self.confirm_events.setdefault(identifier,Event())
        committed=False
        was_awaiting=[False]
        persistence_failed=False
        snapshot_dir=None
        last_step=['']
        try:
            if cancel.is_set():raise RuntimeError('Đã huỷ upload.')
            if not storage.safe_regular(job['video']):raise ValueError('Video đã bị di chuyển/xóa.')
            info=os.stat(job['video'])
            if (info.st_size,info.st_mtime_ns)!=(job['video_size'],job['video_mtime_ns']):raise ValueError('Video đã đổi sau khi xếp lịch; không upload file khác.')
            self._update(identifier,status='running',phase='snapshot',step='',failed_step='',awaiting_deadline=None,started_at=self.clock())
            # Upload an independent, task-private copy, never the mutable source
            # pathname after navigation/auth waits. No hardlink (edits would leak).
            private_root=self.path.parent/'input-snapshots'
            manifest._safe_path(str(private_root));private_root.mkdir(mode=0o700,parents=True,exist_ok=True)
            snapshot_dir=Path(tempfile.mkdtemp(prefix=identifier+'-',dir=private_root))
            snapshot=snapshot_dir/'video.mp4'
            with open(job['video'],'rb') as source, snapshot.open('xb') as target:
                opened=os.fstat(source.fileno())
                if (opened.st_size,opened.st_mtime_ns)!=(job['video_size'],job['video_mtime_ns']):
                    raise ValueError('Video đã đổi trước khi tạo bản sao upload.')
                while True:
                    if cancel.is_set() or self.stop.is_set():raise RuntimeError('Đã huỷ sao chép video upload.')
                    chunk=source.read(1024*1024)
                    if not chunk:break
                    target.write(chunk)
                target.flush();os.fsync(target.fileno())
                after=os.fstat(source.fileno())
            named=os.stat(job['video'],follow_symlinks=False)
            if ((opened.st_dev,opened.st_ino,opened.st_size,opened.st_mtime_ns)!=(after.st_dev,after.st_ino,after.st_size,after.st_mtime_ns)
                    or (opened.st_dev,opened.st_ino)!=(named.st_dev,named.st_ino)):
                raise ValueError('Video thay đổi trong khi sao chép; không upload.')
            self._update(identifier,phase='prepare')
            def checkpoint():
                nonlocal committed,persistence_failed
                if cancel.is_set() or self.stop.is_set():raise RuntimeError('Đã huỷ trước bước đăng cuối.')
                try:
                    self._update(identifier,commit_attempted=True,phase='committing',awaiting_deadline=None)
                except Exception:
                    # This latch lives outside sanitized browser/adapter errors.
                    # Even if they wrap the exception, no later account may post.
                    persistence_failed=True;self.stop.set();self.wake.set()
                    raise
                committed=True
            def progress(**fields):
                allowed={}
                if 'phase' in fields and isinstance(fields['phase'],str):
                    allowed['phase']=fields['phase'][:100]
                if 'percent' in fields:
                    n=fields['percent'];allowed['percent']=max(0,min(99,float(n))) if type(n) in (int,float) and math.isfinite(n) else 0
                if 'step' in fields and fields['step'] in UPLOAD_STEPS:
                    allowed['step']=fields['step'];last_step[0]=fields['step']
                if 'status' in fields and fields['status'] in {'running','awaiting_user_submit'}:
                    allowed['status']=fields['status']
                    if fields['status']=='awaiting_user_submit':
                        was_awaiting[0]=True
                if 'awaiting_deadline' in fields:
                    deadline=fields['awaiting_deadline']
                    if deadline is None or (type(deadline) in (int,float) and math.isfinite(deadline)):
                        allowed['awaiting_deadline']=deadline
                if allowed:
                    durable_tick = ('status' in allowed) or ('awaiting_deadline' in allowed)
                    self._update(identifier,durable=durable_tick,**allowed)
            task_input=copy.deepcopy(job);task_input['video']=str(snapshot)
            result=self.executor(task_input,cancel,progress,checkpoint) or {}
            if result.get('status') not in {'success','draft'}:raise RuntimeError('Không có xác nhận upload/draft từ nền tảng.')
            if not committed:raise RuntimeError('Adapter thiếu checkpoint trước khi đăng; không công bố thành công.')
            self._update(identifier,status='success',phase='done',step='confirm',failed_step='',percent=100,
                         awaiting_deadline=None,trace_path='',result_url=result.get('url',''),
                         message=redaction.redact_text(result.get('message','')),finished_at=self.clock())
        except Exception as error:
            from .adapters import VerificationRequired
            uncertain=committed or was_awaiting[0] or bool(getattr(error,'uncertain',False))
            state=('uncertain' if uncertain else 'error' if persistence_failed
                   else 'needs_verification' if isinstance(error,VerificationRequired)
                   else 'cancelled' if cancel.is_set() or self.stop.is_set() else 'error')
            failed_step=getattr(error,'failed_step','') or last_step[0] or ''
            if failed_step not in UPLOAD_STEPS:
                failed_step=''
            trace_path=getattr(error,'trace_path','') or ''
            if not isinstance(trace_path,str):
                trace_path=''
            self._update(identifier,status=state,phase=state,failed_step=failed_step,trace_path=trace_path,
                         awaiting_deadline=None,commit_attempted=bool(committed or uncertain),
                         error=('Lỗi lưu checkpoint; uploader đã dừng để tránh đăng thiếu xác nhận.' if persistence_failed
                                else redaction.redact_error(error)[:3000]),
                         screenshot_path=getattr(error,'screenshot_path',''),finished_at=self.clock())
        finally:
            if snapshot_dir is not None:
                # Exact random task-owned directory verified above; no project walk.
                if snapshot_dir.parent == self.path.parent/'input-snapshots' and snapshot_dir.name.startswith(identifier+'-'):
                    shutil.rmtree(snapshot_dir,ignore_errors=True)
            if self.on_finish:
                try:self.on_finish(self.get(identifier))
                except Exception:pass  # durable queue remains authoritative

    def _loop(self):
        while not self.stop.is_set():
            self.wake.clear()
            with self.lock:
                pending=[j for j in self.jobs if j['status'] in {'queued','scheduled'}]
                due=next((copy.deepcopy(j) for j in pending if not j.get('scheduled_at') or j['scheduled_at']<=self.clock()),None)
                delay=min([max(.1,j['scheduled_at']-self.clock()) for j in pending if j.get('scheduled_at')]+[60])
            if due:
                try:self._execute(due)
                except Exception:
                    # Persistence failure must never reach another final click.
                    self.stop.set();return
            else:self.wake.wait(delay)

    def shutdown(self):
        self.stop.set();self.wake.set()
        with self.lock:
            for event in self.events.values():event.set()
            worker=self.worker
        if worker:worker.join(timeout=3)
