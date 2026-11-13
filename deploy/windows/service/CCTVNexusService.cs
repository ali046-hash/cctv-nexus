// CCTV NEXUS service host.
//
// Runs one program (the CCTV NEXUS Python application) as a Windows service:
//  - starts it with the settings of a small text file and writes everything it prints to daily
//    log files (kept 90 days),
//  - restarts it when it exits unexpectedly (2, 5, 10, 30, 60 s waits) or stops answering its
//    health address, and records every such event in the Windows Application event log,
//  - stops it gracefully (a named event the application waits for), by force after a timeout,
//  - keeps it in a Windows job object, so it cannot outlive the host.
//
// Built by deploy/build_release.py with the C# compiler that ships with Windows
// (.NET Framework 4.x, C# 5); no third-party code.
//
//   CCTVNexusService.exe --config "C:\ProgramData\CCTV NEXUS\config\app-service.conf"            service manager
//   CCTVNexusService.exe --config "C:\ProgramData\CCTV NEXUS\config\app-service.conf" --console  in a window
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Net;
using System.Reflection;
using System.Runtime.InteropServices;
using System.ServiceProcess;
using System.Text;
using System.Threading;

[assembly: AssemblyTitle("CCTV NEXUS Service Host")]
[assembly: AssemblyProduct("CCTV NEXUS")]
[assembly: AssemblyVersion("1.5.0.0")]
[assembly: AssemblyFileVersion("1.5.0.0")]

namespace CctvNexus
{
    sealed class HostConfig
    {
        public string Name = "CCTVNexus-App";
        public string EventSource = "CCTV NEXUS Hizmet";
        public string Exe;
        public string Args = "";
        public string WorkDir;
        public string LogDir;
        public string LogName = "app";
        public int LogRetentionDays = 90;
        public int StopTimeoutSec = 25;
        public string HealthUrl = "";
        public int HealthIntervalSec = 30;
        public int HealthFailures = 4;
        public int HealthGraceSec = 240;
        public int HealthTimeoutSec = 10;
        public Dictionary<string, string> Env = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
        public List<string> EnvRemove = new List<string>();

        public static HostConfig Load(string path)
        {
            var c = new HostConfig();
            foreach (var raw in File.ReadAllLines(path, Encoding.UTF8))
            {
                var line = raw.Trim();
                if (line.Length == 0 || line.StartsWith("#")) continue;
                int eq = line.IndexOf('=');
                if (eq <= 0) throw new FormatException("Geçersiz satır: " + line);
                string key = line.Substring(0, eq).Trim(), value = line.Substring(eq + 1).Trim();
                if (key.StartsWith("env.", StringComparison.OrdinalIgnoreCase)) { c.Env[key.Substring(4)] = value; continue; }
                switch (key.ToLowerInvariant())
                {
                    case "name": c.Name = value; break;
                    case "event_source": c.EventSource = value; break;
                    case "exe": c.Exe = value; break;
                    case "args": c.Args = value; break;
                    case "workdir": c.WorkDir = value; break;
                    case "log_dir": c.LogDir = value; break;
                    case "log_name": c.LogName = value; break;
                    case "log_retention_days": c.LogRetentionDays = int.Parse(value); break;
                    case "stop_timeout_sec": c.StopTimeoutSec = int.Parse(value); break;
                    case "health_url": c.HealthUrl = value; break;
                    case "health_interval_sec": c.HealthIntervalSec = int.Parse(value); break;
                    case "health_failures": c.HealthFailures = int.Parse(value); break;
                    case "health_grace_sec": c.HealthGraceSec = int.Parse(value); break;
                    case "health_timeout_sec": c.HealthTimeoutSec = int.Parse(value); break;
                    case "env_remove":
                        foreach (var k in value.Split(',')) if (k.Trim().Length > 0) c.EnvRemove.Add(k.Trim());
                        break;
                    default: throw new FormatException("Bilinmeyen ayar: " + key);
                }
            }
            if (string.IsNullOrEmpty(c.Exe) || !File.Exists(c.Exe)) throw new FileNotFoundException("Çalıştırılacak program bulunamadı: " + c.Exe);
            if (string.IsNullOrEmpty(c.WorkDir)) c.WorkDir = Path.GetDirectoryName(c.Exe);
            if (string.IsNullOrEmpty(c.LogDir)) c.LogDir = Path.Combine(Path.GetDirectoryName(Path.GetFullPath(path)), "logs");
            if (c.HealthIntervalSec < 1) c.HealthIntervalSec = 1;
            if (c.HealthFailures < 1) c.HealthFailures = 1;
            return c;
        }
    }

    // One file per day: <log_dir>\<log_name>-YYYY-MM-DD.log; older files than the retention are removed.
    sealed class DailyLog
    {
        readonly string dir, name;
        readonly int retentionDays;
        readonly object gate = new object();
        readonly bool echo;
        StreamWriter writer;
        string day;

        public DailyLog(string dir, string name, int retentionDays, bool echo)
        {
            this.dir = dir; this.name = name; this.retentionDays = retentionDays; this.echo = echo;
            Directory.CreateDirectory(dir);
        }

        public void Write(string source, string text)
        {
            lock (gate)
            {
                var now = DateTime.Now;
                string line = now.ToString("yyyy-MM-dd HH:mm:ss.fff") + " [" + source + "] " + text;
                if (echo) Console.WriteLine(line);
                try
                {
                    string d = now.ToString("yyyy-MM-dd");
                    if (d != day) Open(d);
                    writer.WriteLine(line);
                    writer.Flush();
                }
                catch (Exception)
                {
                    // A full or missing log disk must not stop the application
                    try { if (writer != null) writer.Dispose(); } catch (Exception) { }
                    writer = null; day = null;
                }
            }
        }

        void Open(string d)
        {
            if (writer != null) writer.Dispose();
            var fs = new FileStream(Path.Combine(dir, name + "-" + d + ".log"), FileMode.Append, FileAccess.Write,
                                    FileShare.ReadWrite | FileShare.Delete);
            writer = new StreamWriter(fs, new UTF8Encoding(false));
            day = d;
            try
            {
                foreach (var f in Directory.GetFiles(dir, name + "-*.log"))
                    if (File.GetLastWriteTime(f) < DateTime.Now.AddDays(-retentionDays)) File.Delete(f);
            }
            catch (Exception) { }
        }

        public void Close()
        {
            lock (gate) { if (writer != null) writer.Dispose(); writer = null; day = null; }
        }
    }

    // Windows Application event log ("Events" would clash with ServiceBase.Events)
    static class Journal
    {
        public static string Source = "CCTV NEXUS Hizmet";
        public const int Started = 1000, Stopped = 1001, Ready = 1002, Exited = 1003, NotAnswering = 1004, StartFailed = 1006;

        public static void Write(EventLogEntryType type, int id, string text)
        {
            try { EventLog.WriteEntry(Source, text.Length > 30000 ? text.Substring(0, 30000) : text, type, id); }
            catch (Exception) { }  // no event source (not installed): the log file still has it
        }
    }

    static class Job
    {
        [StructLayout(LayoutKind.Sequential)]
        struct BasicLimits
        {
            public long PerProcessUserTimeLimit, PerJobUserTimeLimit;
            public uint LimitFlags;
            public UIntPtr MinimumWorkingSetSize, MaximumWorkingSetSize;
            public uint ActiveProcessLimit;
            public UIntPtr Affinity;
            public uint PriorityClass, SchedulingClass;
        }

        [StructLayout(LayoutKind.Sequential)]
        struct IoCounters
        {
            public ulong ReadOperationCount, WriteOperationCount, OtherOperationCount, ReadTransferCount, WriteTransferCount, OtherTransferCount;
        }

        [StructLayout(LayoutKind.Sequential)]
        struct ExtendedLimits
        {
            public BasicLimits Basic;
            public IoCounters Io;
            public UIntPtr ProcessMemoryLimit, JobMemoryLimit, PeakProcessMemoryUsed, PeakJobMemoryUsed;
        }

        [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
        static extern IntPtr CreateJobObject(IntPtr attributes, string name);
        [DllImport("kernel32.dll", SetLastError = true)]
        static extern bool SetInformationJobObject(IntPtr job, int infoClass, ref ExtendedLimits info, uint length);
        [DllImport("kernel32.dll", SetLastError = true)]
        static extern bool AssignProcessToJobObject(IntPtr job, IntPtr process);
        [DllImport("kernel32.dll", SetLastError = true)]
        static extern bool TerminateJobObject(IntPtr job, uint exitCode);
        [DllImport("kernel32.dll", SetLastError = true)]
        static extern bool CloseHandle(IntPtr handle);

        // The processes in it are killed when the host exits for any reason (KILL_ON_JOB_CLOSE)
        public static IntPtr CreateKillOnClose()
        {
            IntPtr job = CreateJobObject(IntPtr.Zero, null);
            if (job == IntPtr.Zero) return IntPtr.Zero;
            var info = new ExtendedLimits();
            info.Basic.LimitFlags = 0x2000;
            if (!SetInformationJobObject(job, 9, ref info, (uint)Marshal.SizeOf(typeof(ExtendedLimits))))
            {
                CloseHandle(job);
                return IntPtr.Zero;
            }
            return job;
        }

        public static bool Assign(IntPtr job, Process p) { return job != IntPtr.Zero && AssignProcessToJobObject(job, p.Handle); }
        public static void Terminate(IntPtr job) { if (job != IntPtr.Zero) TerminateJobObject(job, 1); }
        public static void Close(IntPtr job) { if (job != IntPtr.Zero) CloseHandle(job); }
    }

    sealed class Supervisor
    {
        static readonly int[] Delays = { 2, 5, 10, 30, 60 };
        readonly HostConfig cfg;
        readonly DailyLog log;
        readonly ManualResetEvent stopRequested = new ManualResetEvent(false);
        readonly object gate = new object();
        readonly Queue<string> tail = new Queue<string>();
        Thread thread;
        Process child;
        IntPtr job = IntPtr.Zero;
        EventWaitHandle childStop;
        DateTime childStarted;
        int failures;

        public Supervisor(HostConfig cfg, bool echo)
        {
            this.cfg = cfg;
            log = new DailyLog(cfg.LogDir, cfg.LogName, cfg.LogRetentionDays, echo);
        }

        public void Start()
        {
            log.Write("host", "hizmet başladı: " + cfg.Name + " (sürüm " + Assembly.GetExecutingAssembly().GetName().Version + ")");
            Journal.Write(EventLogEntryType.Information, Journal.Started, cfg.Name + " hizmeti başladı.");
            thread = new Thread(Run);
            thread.IsBackground = true;
            thread.Name = "supervisor";
            thread.Start();
        }

        void Line(string text)
        {
            log.Write("app", text);
            lock (tail)
            {
                tail.Enqueue(text);
                while (tail.Count > 40) tail.Dequeue();
            }
        }

        string Tail()
        {
            lock (tail) return string.Join("\r\n", tail.ToArray());
        }

        Process StartChild()
        {
            string stopName = "Local\\CCTVNexus-" + cfg.Name + "-stop-" + Guid.NewGuid().ToString("N");
            childStop = new EventWaitHandle(false, EventResetMode.ManualReset, stopName);
            var psi = new ProcessStartInfo(cfg.Exe, cfg.Args);
            psi.WorkingDirectory = cfg.WorkDir;
            psi.UseShellExecute = false;
            psi.CreateNoWindow = true;
            psi.RedirectStandardOutput = true;
            psi.RedirectStandardError = true;
            psi.StandardOutputEncoding = Encoding.UTF8;
            psi.StandardErrorEncoding = Encoding.UTF8;
            foreach (var k in cfg.EnvRemove) psi.EnvironmentVariables.Remove(k);
            foreach (var kv in cfg.Env) psi.EnvironmentVariables[kv.Key] = kv.Value;
            psi.EnvironmentVariables["CCTV_STOP_EVENT"] = stopName;
            var p = new Process();
            p.StartInfo = psi;
            p.OutputDataReceived += delegate(object s, DataReceivedEventArgs e) { if (e.Data != null) Line(e.Data); };
            p.ErrorDataReceived += delegate(object s, DataReceivedEventArgs e) { if (e.Data != null) Line(e.Data); };
            lock (tail) tail.Clear();
            p.Start();
            job = Job.CreateKillOnClose();
            if (!Job.Assign(job, p)) log.Write("host", "uyarı: uygulama iş nesnesine alınamadı; hizmet zorla kapanırsa ayrıca kapatılmalı");
            p.BeginOutputReadLine();
            p.BeginErrorReadLine();
            childStarted = DateTime.Now;
            lock (gate) child = p;
            log.Write("host", "uygulama başlatıldı, süreç " + p.Id);
            return p;
        }

        void Run()
        {
            while (!stopRequested.WaitOne(0))
            {
                Process p;
                try
                {
                    p = StartChild();
                }
                catch (Exception e)
                {
                    failures++;
                    int wait = Delays[Math.Min(failures - 1, Delays.Length - 1)];
                    string msg = cfg.Name + ": uygulama başlatılamadı: " + e.Message + ". " + wait + " sn sonra yeniden denenecek.";
                    log.Write("host", msg);
                    Journal.Write(EventLogEntryType.Error, Journal.StartFailed, msg);
                    if (stopRequested.WaitOne(wait * 1000)) break;
                    continue;
                }
                // The health check of this child ends when the child does; it never touches the
                // Process object after that (it is disposed before the next child starts)
                var childGone = new ManualResetEvent(false);
                var health = new Thread(delegate() { HealthLoop(p, childGone); });
                health.IsBackground = true;
                health.Name = "health";
                health.Start();
                while (!p.WaitForExit(500))
                    if (stopRequested.WaitOne(0)) break;
                childGone.Set();
                if (stopRequested.WaitOne(0)) break;   // Stop() takes care of the child
                p.WaitForExit();                         // the rest of its output
                health.Join((cfg.HealthTimeoutSec + 5) * 1000);
                double ran = (DateTime.Now - childStarted).TotalSeconds;
                if (ran >= 300) failures = 0;
                failures++;
                int delay = Delays[Math.Min(failures - 1, Delays.Length - 1)];
                string text = cfg.Name + ": uygulama beklenmedik şekilde kapandı (çıkış kodu " + p.ExitCode + ", " + Math.Round(ran) +
                              " sn çalıştı). " + delay + " sn sonra yeniden başlatılıyor.";
                log.Write("host", text);
                Journal.Write(EventLogEntryType.Error, Journal.Exited, text + "\r\n\r\nSon çıktı:\r\n" + Tail());
                CloseChild();
                if (stopRequested.WaitOne(delay * 1000)) break;
            }
        }

        void HealthLoop(Process p, ManualResetEvent childGone)
        {
            try { HealthChecks(p, childGone); }
            catch (Exception e) { log.Write("host", "sağlık kontrolü durdu: " + e.Message); }
        }

        void HealthChecks(Process p, ManualResetEvent childGone)
        {
            if (string.IsNullOrEmpty(cfg.HealthUrl)) return;
            var ends = new WaitHandle[] { stopRequested, childGone };
            bool ready = false;
            int failed = 0;
            DateTime started = DateTime.Now;
            while (WaitHandle.WaitAny(ends, 0) == WaitHandle.WaitTimeout)
            {
                bool ok = Probe();
                if (WaitHandle.WaitAny(ends, 0) != WaitHandle.WaitTimeout) return;
                double age = (DateTime.Now - started).TotalSeconds;
                if (ok)
                {
                    failed = 0;
                    if (!ready)
                    {
                        ready = true;
                        string msg = cfg.Name + ": uygulama hazır, istekleri yanıtlıyor (başlatmadan " + Math.Round(age) + " sn sonra).";
                        log.Write("host", msg);
                        Journal.Write(EventLogEntryType.Information, Journal.Ready, msg);
                    }
                }
                else if (ready || age > cfg.HealthGraceSec)
                {
                    failed++;
                    log.Write("host", "sağlık kontrolü yanıtsız (" + failed + "/" + cfg.HealthFailures + "): " + cfg.HealthUrl);
                    if (failed >= cfg.HealthFailures)
                    {
                        string msg = cfg.Name + ": uygulama " + failed + " kontrol boyunca yanıt vermedi (" + cfg.HealthUrl +
                                     "); kapatılıp yeniden başlatılıyor.";
                        log.Write("host", msg);
                        Journal.Write(EventLogEntryType.Warning, Journal.NotAnswering, msg);
                        Kill(p);
                        return;
                    }
                }
                int waitSec = ready ? cfg.HealthIntervalSec : Math.Min(2, cfg.HealthIntervalSec);
                if (WaitHandle.WaitAny(ends, waitSec * 1000) != WaitHandle.WaitTimeout) return;
            }
        }

        bool Probe()
        {
            try
            {
                var req = (HttpWebRequest)WebRequest.Create(cfg.HealthUrl);
                req.Timeout = cfg.HealthTimeoutSec * 1000;
                req.ReadWriteTimeout = cfg.HealthTimeoutSec * 1000;
                req.Proxy = null;
                req.KeepAlive = false;
                using (var resp = (HttpWebResponse)req.GetResponse()) return (int)resp.StatusCode == 200;
            }
            catch (Exception) { return false; }
        }

        void Kill(Process p)
        {
            try
            {
                if (job != IntPtr.Zero) Job.Terminate(job);
                else if (!p.HasExited) p.Kill();
                p.WaitForExit(10000);
            }
            catch (Exception) { }
        }

        void CloseChild()
        {
            lock (gate)
            {
                if (child != null) { try { child.Dispose(); } catch (Exception) { } child = null; }
                Job.Close(job);
                job = IntPtr.Zero;
                if (childStop != null) { childStop.Dispose(); childStop = null; }
            }
        }

        public void Stop(int timeoutSec)
        {
            stopRequested.Set();
            Process p;
            lock (gate) p = child;
            if (p != null)
            {
                try
                {
                    if (!p.HasExited)
                    {
                        log.Write("host", "durdurma isteği: uygulamaya kapanma sinyali gönderildi");
                        try { childStop.Set(); } catch (Exception) { }
                        if (!p.WaitForExit(timeoutSec * 1000))
                        {
                            log.Write("host", timeoutSec + " sn içinde kapanmadı; zorla kapatılıyor");
                            Kill(p);
                        }
                        else p.WaitForExit();
                    }
                    log.Write("host", "uygulama kapandı, çıkış kodu " + p.ExitCode);
                }
                catch (Exception e) { log.Write("host", "durdurmada hata: " + e.Message); }
            }
            if (thread != null) thread.Join(5000);
            CloseChild();
            log.Write("host", "hizmet durdu");
            Journal.Write(EventLogEntryType.Information, Journal.Stopped, cfg.Name + " hizmeti durdu.");
            log.Close();
        }
    }

    sealed class HostService : ServiceBase
    {
        readonly HostConfig cfg;
        readonly string loadError;
        Supervisor sup;

        public HostService(HostConfig cfg, string name, string loadError)
        {
            this.cfg = cfg;
            this.loadError = loadError;
            ServiceName = name;
            CanStop = true;
            CanShutdown = true;
            CanPauseAndContinue = false;
            AutoLog = false;
        }

        protected override void OnStart(string[] args)
        {
            if (cfg == null)
            {
                Journal.Write(EventLogEntryType.Error, Journal.StartFailed, ServiceName + ": ayar dosyası okunamadı: " + loadError);
                ExitCode = 1064;
                throw new InvalidOperationException(loadError);
            }
            sup = new Supervisor(cfg, false);
            sup.Start();
        }

        protected override void OnStop()
        {
            if (sup == null) return;
            RequestAdditionalTime((cfg.StopTimeoutSec + 20) * 1000);
            sup.Stop(cfg.StopTimeoutSec);
        }

        protected override void OnShutdown()
        {
            if (sup != null) sup.Stop(Math.Min(cfg.StopTimeoutSec, 8));
        }
    }

    static class Program
    {
        static int Main(string[] args)
        {
            string configPath = null;
            bool console = false;
            for (int i = 0; i < args.Length; i++)
            {
                if (args[i] == "--config" && i + 1 < args.Length) configPath = args[++i];
                else if (args[i] == "--console") console = true;
            }
            AppDomain.CurrentDomain.UnhandledException += delegate(object s, UnhandledExceptionEventArgs e)
            {
                Journal.Write(EventLogEntryType.Error, Journal.StartFailed, "CCTV NEXUS hizmet programı beklenmedik bir hatayla kapandı: " + e.ExceptionObject);
            };
            ServicePointManager.SecurityProtocol |= SecurityProtocolType.Tls12;
            // The health address is this computer's own app; HTTPS there may use the IT certificate
            ServicePointManager.ServerCertificateValidationCallback = delegate { return true; };

            HostConfig cfg = null;
            string error = null;
            try
            {
                if (configPath == null) throw new ArgumentException("--config verilmedi");
                cfg = HostConfig.Load(configPath);
                Journal.Source = cfg.EventSource;
            }
            catch (Exception e) { error = e.Message; }

            if (console)
            {
                if (cfg == null) { Console.Error.WriteLine("Ayar dosyası okunamadı: " + error); return 2; }
                var sup = new Supervisor(cfg, true);
                var stop = new EventWaitHandle(false, EventResetMode.ManualReset, "Local\\CCTVNexusConsoleStop-" + cfg.Name);
                Console.CancelKeyPress += delegate(object s, ConsoleCancelEventArgs e) { e.Cancel = true; stop.Set(); };
                sup.Start();
                stop.WaitOne();
                sup.Stop(cfg.StopTimeoutSec);
                return 0;
            }
            ServiceBase.Run(new HostService(cfg, cfg != null ? cfg.Name : "CCTVNexus-App", error));
            return 0;
        }
    }
}
