"""Explicit media copies, bounded CPU/memory/time/output. No URLs/playlists or shell."""
import json,os,shutil,stat,subprocess,tempfile,threading,time
from pathlib import Path
VIDEO_EXTS=frozenset('mp4 mkv avi mov webm m4v flv wmv ts m2ts mts mpeg mpg ogv 3gp 3g2 vob'.split())
AUDIO_EXTS=frozenset('mp3 wav wave flac ogg oga opus aac m4a m4b wma aif aiff amr ac3 aiff aifc au mka'.split())
MAX_INPUT_BYTES=20*1024**3
MAX_OUTPUT_BYTES=10*1024**3
MAX_SECONDS=4*3600
DEMUX={**dict.fromkeys(['mp4','mov','m4v','m4a','m4b','3gp','3g2'],'mov'),**dict.fromkeys(['mkv','webm','mka'],'matroska'),**dict.fromkeys(['ts','m2ts','mts'],'mpegts'),**dict.fromkeys(['mpeg','mpg','vob'],'mpeg'),**dict.fromkeys(['ogg','oga','ogv','opus'],'ogg'),**dict.fromkeys(['wmv','wma'],'asf'),**dict.fromkeys(['wav','wave'],'wav'),**dict.fromkeys(['aif','aiff','aifc'],'aiff'),'avi':'avi','flv':'flv','mp3':'mp3','flac':'flac','aac':'aac','amr':'amr','ac3':'ac3','au':'au'}
LOCK_PATH=Path(os.environ.get('PHNX_MEDIA_CONVERT_LOCK') or Path(__import__('tempfile').gettempdir())/'rag-conversion.lock')
_local=threading.Lock()
class MediaConversionError(RuntimeError):
    def __init__(self,detail):self.detail=detail;super().__init__(detail)
def can_convert(name,target):
    ext=Path(str(name)).suffix.lower().lstrip('.')
    return target in ('mp4','mp3') and (ext in VIDEO_EXTS or target=='mp3' and ext in AUDIO_EXTS and ext!='mp3')

class ResourceJob:
    def __init__(self, memory_bytes=1024**3, active_processes=1):
        if type(memory_bytes) is not int or not 128*1024**2 <= memory_bytes <= 4*1024**3:
            raise ValueError('Limite mémoire invalide.')
        if type(active_processes) is not int or not 1 <= active_processes <= 2:
            raise ValueError('Limite de processus invalide.')
        self.handle=None;self.memory_bytes=memory_bytes;self.active_processes=active_processes
    def attach(self,process):
        if os.name!='nt':      # version autonome : un gardien arrête le moteur si ce programme meurt, même tué
            import sys
            self.garde=subprocess.Popen([sys.executable,'-I','-c','import os,sys;sys.stdin.buffer.read()\ntry:os.kill(int(sys.argv[1]),9)\nexcept OSError:pass',str(process.pid)],stdin=subprocess.PIPE,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,start_new_session=True)
            return
        import ctypes as c
        from ctypes import wintypes as w
        class BASIC(c.Structure):
            _fields_=[('perProcess',c.c_longlong),('perJob',c.c_longlong),('flags',w.DWORD),('minWorking',c.c_size_t),('maxWorking',c.c_size_t),('active',w.DWORD),('affinity',c.c_size_t),('priority',w.DWORD),('scheduling',w.DWORD)]
        class IO(c.Structure):_fields_=[(n,c.c_ulonglong) for n in ['readOps','writeOps','otherOps','readBytes','writeBytes','otherBytes']]
        class EXT(c.Structure):_fields_=[('basic',BASIC),('io',IO),('processMemory',c.c_size_t),('jobMemory',c.c_size_t),('peakProcess',c.c_size_t),('peakJob',c.c_size_t)]
        k=c.WinDLL('kernel32',use_last_error=True)
        k.CreateJobObjectW.argtypes=[c.c_void_p,w.LPCWSTR];k.CreateJobObjectW.restype=w.HANDLE
        k.SetInformationJobObject.argtypes=[w.HANDLE,c.c_int,c.c_void_p,w.DWORD];k.SetInformationJobObject.restype=w.BOOL
        k.AssignProcessToJobObject.argtypes=[w.HANDLE,w.HANDLE];k.AssignProcessToJobObject.restype=w.BOOL
        k.CloseHandle.argtypes=[w.HANDLE];k.CloseHandle.restype=w.BOOL
        self.k=k;self.handle=k.CreateJobObjectW(None,None)
        limits=EXT();limits.basic.flags=0x2000|0x100|0x200|0x8;limits.basic.active=self.active_processes
        limits.processMemory=self.memory_bytes;limits.jobMemory=self.memory_bytes
        if not self.handle or not k.SetInformationJobObject(self.handle,9,c.byref(limits),c.sizeof(limits)) or not k.AssignProcessToJobObject(self.handle,w.HANDLE(int(process._handle))):
            process.kill();process.wait();self.close();raise MediaConversionError('Impossible de limiter les ressources de conversion.')
    def close(self):
        g=getattr(self,'garde',None)
        if g:self.garde=None;g.kill();g.wait();g.stdin.close()
        if self.handle:self.k.CloseHandle(self.handle);self.handle=None

def _run(args,timeout,output=None,limit=None,capture=False):
    job=ResourceJob();process=None
    with tempfile.TemporaryFile() as stdout:
        try:
            process=subprocess.Popen(args,stdin=subprocess.DEVNULL,stdout=stdout if capture else subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            job.attach(process);deadline=time.monotonic()+timeout
            while process.poll() is None:
                if time.monotonic()>deadline:raise MediaConversionError('La conversion dépasse la durée autorisée.')
                if capture and os.fstat(stdout.fileno()).st_size>262144:raise MediaConversionError('Analyse média trop volumineuse.')
                if output:
                    if output.exists() and output.stat().st_size>limit:raise MediaConversionError('Le résultat dépasse la taille autorisée.')
                    if shutil.disk_usage(output.parent).free<256*1024**2:raise MediaConversionError('Espace disque insuffisant pour terminer la conversion.')
                time.sleep(.1)
            if process.returncode:raise MediaConversionError('Conversion impossible : fichier endommagé, format non pris en charge ou piste absente.')
            if capture:
                stdout.seek(0);data=stdout.read(262145)
                if len(data)>262144:raise MediaConversionError('Analyse média trop volumineuse.')
                return data
        finally:
            if process and process.poll() is None:process.kill();process.wait()
            job.close()

def _probe(source,demux):
    tool=shutil.which('ffprobe')
    if not tool:raise MediaConversionError('Outil ffprobe indisponible.')
    args=[tool,'-v','error','-protocol_whitelist','file','-threads','2','-f',demux,'-i',str(source),'-show_entries','format=duration:stream=codec_type,index,codec_name:stream_disposition=default','-of','json']
    try:return json.loads(_run(args,30,capture=True))
    except (ValueError,TypeError):raise MediaConversionError('Analyse média invalide.') from None

def convert(source,destination,target,*,source_name=None,max_output_bytes=MAX_OUTPUT_BYTES):
    source=Path(source);destination=Path(destination)
    name=source_name or source.name
    if not can_convert(name,target):raise MediaConversionError('Cette conversion ne correspond pas au type de fichier.')
    if not isinstance(max_output_bytes,int) or isinstance(max_output_bytes,bool) or max_output_bytes<1024:raise MediaConversionError('Quota insuffisant pour cette conversion.')
    cap=min(max_output_bytes,MAX_OUTPUT_BYTES)
    if source.is_symlink() or not source.is_file():raise MediaConversionError('Fichier source indisponible.')
    before=source.stat()
    if not 0<before.st_size<=MAX_INPUT_BYTES:raise MediaConversionError('Fichier vide ou supérieur à 20 Gio.')
    if source.resolve()==destination.resolve() or destination.exists():raise MediaConversionError('Le fichier original et les résultats existants sont conservés.')
    destination.parent.mkdir(parents=True,exist_ok=True)
    if shutil.disk_usage(destination.parent).free<512*1024**2:raise MediaConversionError('Espace disque insuffisant.')
    if not _local.acquire(blocking=False):raise MediaConversionError('Une conversion est déjà en cours. Réessaie dans un instant.')
    lock=None;created=False;work=None;requested_destination=destination;requested_created=False
    try:
        LOCK_PATH.parent.mkdir(parents=True,exist_ok=True);lock=LOCK_PATH.open('a+b');lock.seek(0,2)
        if lock.tell()==0:lock.write(b'0');lock.flush()
        lock.seek(0)
        try:
            if os.name=='nt':
                import msvcrt;msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl;fcntl.flock(lock.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError:raise MediaConversionError('Une conversion est déjà en cours sur le serveur. Réessaie dans un instant.') from None
        work=tempfile.TemporaryDirectory(prefix='phnx-convert-',dir=destination.parent)
        destination=Path(work.name)/('result.'+target)
        demux=DEMUX[Path(name).suffix.lower().lstrip('.')];info=_probe(source,demux)
        streams=info.get('streams',[])
        if len(streams)>64:raise MediaConversionError('Trop de pistes dans ce fichier média.')
        if not any(s.get('codec_type')==('video' if target=='mp4' else 'audio') for s in streams):raise MediaConversionError('Aucune piste '+('vidéo' if target=='mp4' else 'audio')+' à convertir.')
        tool=shutil.which('ffmpeg')
        if not tool:raise MediaConversionError('Outil ffmpeg indisponible.')
        args=[tool,'-nostdin','-hide_banner','-loglevel','error','-n','-threads','2','-filter_threads','1','-protocol_whitelist','file','-f',demux,'-i',str(source),'-map_metadata','-1','-map_chapters','-1','-dn']
        if target=='mp4':args+=['-map','0:v:0','-map','0:a?','-vf',"scale=trunc(iw/2)*2:trunc(ih/2)*2",'-c:v','libx264','-preset','veryfast','-crf','20','-pix_fmt','yuv420p','-threads','2','-c:a','aac','-b:a','192k','-movflags','+faststart']
        else:
            audios=[track for track in streams if track.get('codec_type')=='audio']
            selected=next((track for track in audios if track.get('disposition',{}).get('default')),audios[0])
            args+=['-map','0:'+str(int(selected['index'])),'-vn','-sn','-c:a','libmp3lame','-b:a','192k','-threads','2']
        if target=='mp4':
            for track in streams:
                if track.get('codec_type')=='subtitle' and track.get('codec_name') in ('subrip','ass','ssa','webvtt','mov_text','text') and isinstance(track.get('index'),int):
                    args+=['-map','0:'+str(track['index'])]
            args+=['-c:s','mov_text']
        args+=['-fs',str(cap),'-f',target,str(destination)];created=True
        _run(args,MAX_SECONDS,destination,cap)
        if not destination.is_file() or destination.stat().st_size<1 or destination.stat().st_size>=cap-1024:raise MediaConversionError('Résultat vide ou limite de taille atteinte. Aucun fichier tronqué conservé.')
        after=source.stat()
        if (before.st_size,before.st_mtime_ns)!=(after.st_size,after.st_mtime_ns):raise MediaConversionError('Le fichier source a changé pendant la conversion.')
        # Verify completed duration so -fs cannot silently publish a truncated copy.
        result=_probe(destination,'mov' if target=='mp4' else 'mp3')
        try:
            duration=float(info.get('format',{}).get('duration',0));out_duration=float(result.get('format',{}).get('duration',0))
        except (TypeError,ValueError):duration=out_duration=0
        if duration>1 and out_duration<duration-max(.5,duration*.005):raise MediaConversionError('Conversion incomplète : aucun résultat tronqué conservé.')
        # Same-volume publication without a second full-size disk copy.
        # Windows rename refuses an existing destination; POSIX link is exclusive.
        if os.name=='nt':os.rename(destination,requested_destination)
        else:os.link(destination,requested_destination);destination.unlink()
        requested_created=True
        return requested_destination
    finally:
        if lock:lock.close()
        _local.release()
        # Delete only the new temporary derivative on failure, never the source.
        if work:work.cleanup()
        if requested_created and __import__('sys').exc_info()[0] is not None:requested_destination.unlink(missing_ok=True)
