// Copyright (c) 2026 the Tumaloop authors. Licensed under the Business Source License 1.1: see LICENSE.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Runtime.InteropServices;
using System.IO;
using System.Linq;
using System.Net;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Web.Script.Serialization;
using Windows.Foundation;
using Windows.ApplicationModel.Calls;

public static class TumaloopNativeCalls
{
    static readonly JavaScriptSerializer Json = new JavaScriptSerializer();
    static readonly object Gate = new object();
    static readonly HashSet<Guid> Lines = new HashSet<Guid>();
    static readonly Dictionary<string, DateTime> Ringing = new Dictionary<string, DateTime>();
    static readonly HashSet<string> Handled = new HashSet<string>();
    static readonly HashSet<string> AnswerAttempted = new HashSet<string>();
    static readonly HashSet<string> ConfirmedAnswered = new HashSet<string>();
    static readonly Dictionary<string, string> PreviousStates = new Dictionary<string, string>();
    static string DirectoryPath;
    static string Token;
    static string Generation;
    static PhoneCall OwnedCall;
    static DateTime VoiceStarted;
    static bool SawVoiceRunning;
    static int Answered;
    static int AnswerRequests;
    static string LastCallError;
    static string LastCommand;
    static string CommandStatus;
    static string PendingOutgoing;
    static string PendingGoal;
    static string PendingPerson;
    static DateTime PendingSince;
    static HashSet<string> WhatsAppCallsBeforeDial;
    const string WhatsAppPending = "whatsapp-ui-pending";

    [StructLayout(LayoutKind.Sequential)] struct RECT { public int Left, Top, Right, Bottom; }
    [DllImport("user32.dll")] static extern bool SetProcessDPIAware();
    [DllImport("user32.dll")] static extern bool GetWindowRect(IntPtr h, out RECT r);
    [DllImport("user32.dll")] static extern bool MoveWindow(IntPtr h, int x, int y, int w, int hh, bool repaint);
    [DllImport("user32.dll")] static extern bool ShowWindow(IntPtr h, int cmd);
    [DllImport("user32.dll")] static extern bool SetForegroundWindow(IntPtr h);
    [DllImport("user32.dll")] static extern bool SetCursorPos(int x, int y);
    [DllImport("user32.dll")] static extern void mouse_event(uint flags, uint x, uint y, uint data, UIntPtr extra);
    [DllImport("user32.dll")] static extern int GetSystemMetrics(int index);

    // Windows marks WhatsApp's VoIP line CanDial=false, so outgoing WhatsApp calls are
    // started in WhatsApp Desktop itself: open the contact's chat, then press its voice-call button.
    static void DialWhatsAppDesktop(string number)
    {
        Process.Start(new ProcessStartInfo("whatsapp://send?phone=" + number.TrimStart('+')) { UseShellExecute = true });
        Thread.Sleep(3500);
        var app = Process.GetProcessesByName("WhatsApp.Root").FirstOrDefault(p => p.MainWindowHandle != IntPtr.Zero);
        if (app == null) throw new InvalidOperationException("WhatsApp Desktop window not found");
        IntPtr window = app.MainWindowHandle;
        ShowWindow(window, 9);
        int screenW = GetSystemMetrics(0), screenH = GetSystemMetrics(1);
        int w = Math.Min(1440, screenW - 40), h = Math.Min(900, screenH - 100);
        MoveWindow(window, (screenW - w) / 2, 40, w, h, true);
        SetForegroundWindow(window);
        Thread.Sleep(1200);
        RECT r;
        if (!GetWindowRect(window, out r)) throw new InvalidOperationException("WhatsApp window position unavailable");
        SetCursorPos(r.Right - 156, r.Top + 71);
        Thread.Sleep(150);
        mouse_event(0x0002, 0, 0, 0, UIntPtr.Zero);
        mouse_event(0x0004, 0, 0, 0, UIntPtr.Zero);
    }
    static readonly string DefaultGoal = "Find out who is calling, take a message for the phone owner, and confirm callback details. Do not make commitments.";

    static void Trace(string stage, string provider, string id, string detail)
    {
        string key = null;
        if (id != null)
        {
            using (var hash = SHA256.Create())
                key = BitConverter.ToString(hash.ComputeHash(Encoding.UTF8.GetBytes(id))).Replace("-", "").Substring(0, 12);
        }
        var path = Path.Combine(DirectoryPath, "logs", "call-transitions.jsonl");
        File.AppendAllText(path, Json.Serialize(new { at = DateTimeOffset.UtcNow.ToUnixTimeSeconds(),
            stage = stage, provider = provider, call_key = key, detail = detail }) + "\n");
    }

    static T Wait<T>(IAsyncOperation<T> operation)
    {
        var info = (IAsyncInfo)operation;
        var until = DateTime.UtcNow.AddSeconds(5);
        while (info.Status == AsyncStatus.Started)
        {
            if (DateTime.UtcNow > until) throw new TimeoutException("Call API timed out");
            Thread.Sleep(10);
        }
        return operation.GetResults();
    }

    static Dictionary<string, object> Read(string name)
    {
        var path = Path.Combine(DirectoryPath, name);
        if (!File.Exists(path)) return new Dictionary<string, object>();
        return Json.Deserialize<Dictionary<string, object>>(File.ReadAllText(path));
    }

    static string Text(Dictionary<string, object> data, string key, string fallback)
    {
        object value;
        return data.TryGetValue(key, out value) && value is string ? (string)value : fallback;
    }

    static bool Flag(Dictionary<string, object> data, string key)
    {
        object value;
        return data.TryGetValue(key, out value) && value is bool && (bool)value;
    }

    static int Number(Dictionary<string, object> data, string key, int fallback)
    {
        object value;
        return data.TryGetValue(key, out value) && value is int ? (int)value : fallback;
    }

    static void WriteState(object value)
    {
        string path = Path.Combine(DirectoryPath, "call-state.json");
        string temporary = path + ".tmp";
        File.WriteAllText(temporary, Json.Serialize(value), Encoding.UTF8);
        if (File.Exists(path)) File.Replace(temporary, path, null);
        else File.Move(temporary, path);
    }

    static Dictionary<string, object> Control(string route, object body)
    {
        var request = (HttpWebRequest)WebRequest.Create("http://127.0.0.1:8767/" + route);
        request.Timeout = 6000;
        request.ReadWriteTimeout = 6000;
        request.Proxy = null;
        request.Headers["Authorization"] = "Bearer " + Token;
        if (body != null)
        {
            request.Method = "POST";
            request.ContentType = "application/json";
            var bytes = Encoding.UTF8.GetBytes(Json.Serialize(body));
            request.ContentLength = bytes.Length;
            using (var stream = request.GetRequestStream()) stream.Write(bytes, 0, bytes.Length);
        }
        using (var response = request.GetResponse())
        using (var reader = new StreamReader(response.GetResponseStream()))
            return Json.Deserialize<Dictionary<string, object>>(reader.ReadToEnd());
    }

    public static bool WhatsAppRunning()
    {
        return Process.GetProcessesByName("WhatsApp.Root").Length > 0;
    }

    public static string Provider(PhoneLine line)
    {
        if (line.Transport == PhoneLineTransport.Bluetooth && line.DisplayName == "iPhone") return "phone";
        if (line.Transport == PhoneLineTransport.VoipApp &&
            String.Equals(line.NetworkName, "WhatsApp", StringComparison.OrdinalIgnoreCase)) return "whatsapp";
        return null;
    }

    public static bool ShouldAnswer(bool enabled, bool eligible, string state, bool busy, double elapsed, int delay)
    {
        return enabled && eligible && state == "Incoming" && !busy && elapsed >= delay;
    }

    public static bool ShouldHandoff(bool enabled, bool eligible, string state, bool observedIncoming, bool requestedOutgoing)
    {
        return state == "Talking" && (requestedOutgoing || (enabled && eligible && observedIncoming));
    }

    public static bool IsBusyConversation(string state)
    {
        return state == "Talking" || state == "Held";
    }

    public static bool ShouldEndAfterVoice(int exitCode, bool audioPlayed, bool manuallyStopped)
    {
        return !manuallyStopped && exitCode == 0 && audioPlayed;
    }

    static List<PhoneLine> GetLines()
    {
        Guid[] ids;
        lock (Gate) { ids = new Guid[Lines.Count]; Lines.CopyTo(ids); }
        var result = new List<PhoneLine>();
        foreach (var id in ids)
        {
            var line = Wait(PhoneLine.FromIdAsync(id));
            if (line != null && Provider(line) != null) result.Add(line);
        }
        return result;
    }

    static void ProcessCommand(List<PhoneLine> lines)
    {
        var command = Read("call-command.json");
        string id = Text(command, "id", "");
        if (id == "" || id == LastCommand) return;
        LastCommand = id;
        CommandStatus = "Processing";
        string action = Text(command, "action", "");
        if (action == "end")
        {
            if (OwnedCall != null)
            {
                Wait(OwnedCall.EndAsync());
                Control("stop", new { reason = "call_ended" });
                OwnedCall = null;
            }
            else if (PendingOutgoing != null)
            {
                Wait(PhoneCall.GetFromId(PendingOutgoing).EndAsync());
                PendingOutgoing = null;
            }
            CommandStatus = "Succeeded";
            return;
        }
        if (action != "dial") throw new InvalidOperationException("Unsupported call command");
        string provider = Text(command, "provider", "phone");
        string number = Text(command, "number", "");
        if (!Regex.IsMatch(number, @"^\+[1-9][0-9]{6,14}$")) throw new InvalidOperationException("Invalid call number");
        PhoneLine selected = null;
        foreach (var line in lines)
        {
            var calls = Wait(line.GetAllActivePhoneCallsAsync());
            if (calls.OperationStatus != PhoneLineOperationStatus.Succeeded) throw new InvalidOperationException("Call query failed");
            if (calls.AllActivePhoneCalls.Any(call => call.Status != PhoneCallStatus.Ended && call.Status != PhoneCallStatus.Lost))
                throw new InvalidOperationException("Another call is present");
            if (Provider(line) == provider) selected = line;
        }
        // WhatsApp only registers its Windows call line after its first call in a session,
        // so after a reboot there is no line yet: dial through WhatsApp Desktop anyway.
        if (selected == null && !(provider == "whatsapp" && WhatsAppRunning()))
            throw new InvalidOperationException("Requested calling app is unavailable");
        PendingGoal = Text(command, "goal", DefaultGoal);
        PendingPerson = Text(command, "other_person", "Call recipient");
        PendingSince = DateTime.UtcNow;
        if (provider == "whatsapp" && (selected == null || !selected.CanDial))
        {
            WhatsAppCallsBeforeDial = selected == null ? new HashSet<string>() : new HashSet<string>(
                Wait(selected.GetAllActivePhoneCallsAsync()).AllActivePhoneCalls.Select(call => call.CallId));
            DialWhatsAppDesktop(number);
            PendingOutgoing = WhatsAppPending;
            Trace("dial_request", provider, null, "WhatsApp Desktop call button pressed");
            CommandStatus = "Succeeded";
            return;
        }
        var result = Wait(selected.DialWithResultAsync(number, Text(command, "other_person", "")));
        if (result.DialCallStatus != PhoneCallOperationStatus.Succeeded) throw new InvalidOperationException("Dial request failed");
        PendingOutgoing = result.DialedCall.CallId;
        CommandStatus = "Succeeded";
    }

    static void Run()
    {
        var store = Wait(PhoneCallManager.RequestStoreAsync());
        var enumerated = new ManualResetEventSlim(false);
        var watcher = store.RequestLineWatcher();
        watcher.LineAdded += (sender, args) => { lock (Gate) { Lines.Add(args.LineId); } };
        watcher.LineRemoved += (sender, args) => { lock (Gate) { Lines.Remove(args.LineId); } };
        watcher.EnumerationCompleted += (sender, args) => enumerated.Set();
        watcher.Start();
        enumerated.Wait(5000);
        var lastState = DateTime.MinValue;
        while (!File.Exists(Path.Combine(DirectoryPath, "call-monitor.stop")) &&
               File.ReadAllText(Path.Combine(DirectoryPath, "call-monitor-generation.txt")).Trim() == Generation)
        {
            try
            {
                var settings = Read("call-settings.json");
                bool enabled = Flag(settings, "enabled");
                // A surviving helper must not answer calls if its voice controller has stopped.
                Control("status", null);
                int delay = Math.Max(3, Math.Min(30, Number(settings, "answer_delay_seconds", 5)));
                int maximum = Math.Max(30, Math.Min(600, Number(settings, "max_call_seconds", 600)));
                var lines = GetLines();
                ProcessCommand(lines);
                var calls = new List<PhoneCall>();
                var callProviders = new Dictionary<string, string>();
                var providers = new HashSet<string>();
                foreach (var line in lines)
                {
                    string provider = Provider(line);
                    providers.Add(provider);
                    var result = Wait(line.GetAllActivePhoneCallsAsync());
                    if (result.OperationStatus != PhoneLineOperationStatus.Succeeded)
                        throw new InvalidOperationException("Call query failed");
                    foreach (var call in result.AllActivePhoneCalls)
                    {
                        if (call.Status == PhoneCallStatus.Ended || call.Status == PhoneCallStatus.Lost) continue;
                        calls.Add(call);
                        callProviders[call.CallId] = provider;
                    }
                }
                if (WhatsAppRunning()) providers.Add("whatsapp");  // dialable via WhatsApp Desktop even before its line exists
                if (PendingOutgoing == WhatsAppPending)
                {
                    var adopted = calls.FirstOrDefault(call => callProviders[call.CallId] == "whatsapp" &&
                        call.Status != PhoneCallStatus.Incoming && !WhatsAppCallsBeforeDial.Contains(call.CallId));
                    if (adopted != null)
                    {
                        PendingOutgoing = adopted.CallId;
                        Trace("dial_adopted", "whatsapp", adopted.CallId, adopted.Status.ToString());
                    }
                }
                if (PendingOutgoing != null && (DateTime.UtcNow - PendingSince).TotalSeconds > 90 &&
                    !calls.Any(call => call.CallId == PendingOutgoing))
                {
                    Trace("dial_expired", null, null, "Outgoing call never connected");
                    PendingOutgoing = null;
                }
                bool busy = PendingOutgoing != null || calls.Any(call => IsBusyConversation(call.Status.ToString()));
                int incoming = 0;
                var present = new HashSet<string>();
                foreach (var call in calls)
                {
                    string id = call.CallId;
                    present.Add(id);
                    bool eligible = Flag(settings, callProviders[id]);
                    string currentState = call.Status.ToString();
                    if (!PreviousStates.ContainsKey(id) || PreviousStates[id] != currentState)
                    {
                        Trace("state", callProviders[id], id, currentState);
                        PreviousStates[id] = currentState;
                    }
                    if (call.Status == PhoneCallStatus.Incoming)
                    {
                        incoming++;
                        if (!Ringing.ContainsKey(id)) Ringing[id] = DateTime.UtcNow;
                        if (ShouldAnswer(enabled, eligible && !AnswerAttempted.Contains(id), "Incoming", busy,
                                         (DateTime.UtcNow - Ringing[id]).TotalSeconds, delay))
                        {
                            AnswerAttempted.Add(id);
                            var accepted = Wait(call.AcceptIncomingAsync());
                            Trace("answer_request", callProviders[id], id, accepted.ToString());
                            if (accepted != PhoneCallOperationStatus.Succeeded)
                                throw new InvalidOperationException("Answer request failed");
                            AnswerRequests++;
                            busy = true;
                        }
                    }
                    if (call.Status == PhoneCallStatus.Talking && OwnedCall == null && !Handled.Contains(id))
                    {
                        bool requested = id == PendingOutgoing;
                        // WhatsApp's native call object need not expose caller direction/info.
                        // The incoming state was observed directly before answering this same call.
                        bool observedIncoming = Ringing.ContainsKey(id) || AnswerAttempted.Contains(id);
                        if (ShouldHandoff(enabled, eligible, currentState, observedIncoming, requested))
                        {
                            if (AnswerAttempted.Contains(id) && ConfirmedAnswered.Add(id)) Answered++;
                            Trace("voice_start_request", callProviders[id], id, "Talking confirmed");
                            if (callProviders[id] == "phone")
                            {
                                var routed = Wait(call.ChangeAudioDeviceAsync(PhoneCallAudioDevice.LocalDevice));
                                Trace("audio_route", "phone", id, routed.ToString());
                                if (routed != PhoneCallOperationStatus.Succeeded)
                                    throw new InvalidOperationException("PC audio routing failed");
                            }
                            Control("start", new { call_connected = true,
                                direction = requested ? "outgoing" : "incoming",
                                other_person = requested ? PendingPerson : "Caller",
                                goal = requested ? PendingGoal : DefaultGoal, max_seconds = maximum });
                            OwnedCall = call;
                            VoiceStarted = DateTime.UtcNow;
                            SawVoiceRunning = false;
                            Handled.Add(id);
                            LastCallError = null;
                            Trace("voice_start_accepted", callProviders[id], id, "Controller accepted");
                            PendingOutgoing = null;
                        }
                    }
                }
                if (OwnedCall != null)
                {
                    bool ended = !present.Contains(OwnedCall.CallId) ||
                                 OwnedCall.Status == PhoneCallStatus.Ended || OwnedCall.Status == PhoneCallStatus.Lost;
                    if (ended)
                    {
                        Trace("voice_stop", null, OwnedCall.CallId, "Windows no longer reports the connected call");
                        Control("stop", new { reason = "call_ended" });
                        OwnedCall = null;
                    }
                    else
                    {
                        var voice = Control("status", null);
                        bool running = Flag(voice, "running");
                        if (running) SawVoiceRunning = true;
                        if (!running && (SawVoiceRunning || (DateTime.UtcNow - VoiceStarted).TotalSeconds > 15))
                        {
                            object rawMetrics;
                            var metrics = voice.TryGetValue("voice_metrics", out rawMetrics)
                                ? rawMetrics as Dictionary<string, object> : null;
                            bool played = metrics != null && Number(metrics, "played_audio_bytes", 0) > 0;
                            int exit = Number(voice, "last_exit_code", -1);
                            bool manual = Text(voice, "last_stop_reason", "") == "manual";
                            if (ShouldEndAfterVoice(exit, played, manual))
                            {
                                Trace("end_call_request", null, OwnedCall.CallId, "Voice completed successfully after audio playback");
                                Wait(OwnedCall.EndAsync());
                            }
                            else
                            {
                                Trace("voice_stopped_keep_call", null, OwnedCall.CallId,
                                    manual ? "Manual voice stop" : "Voice failed or no audio played; call left open");
                                if (!manual) LastCallError = "VoiceFailedCallKeptOpen";
                            }
                            OwnedCall = null;
                        }
                    }
                }
                Ringing.Keys.ToList().ForEach(id => {
                    if (!present.Contains(id)) {
                        Trace("call_gone", null, id, "No longer reported by Windows");
                        Ringing.Remove(id);
                    }
                });
                Handled.RemoveWhere(id => !present.Contains(id));
                AnswerAttempted.RemoveWhere(id => !present.Contains(id));
                ConfirmedAnswered.RemoveWhere(id => !present.Contains(id));
                PreviousStates.Keys.ToList().ForEach(id => { if (!present.Contains(id)) PreviousStates.Remove(id); });
                if ((DateTime.UtcNow - lastState).TotalSeconds >= 2)
                {
                    WriteState(new { ready = true, automatic_answering = enabled,
                        providers = new List<string>(providers), incoming_calls = incoming,
                        voice_handoff_active = OwnedCall != null, answered_calls = Answered,
                        answer_requests = AnswerRequests, active_calls = calls.Count,
                        last_error = LastCallError, last_command_id = LastCommand, last_command_status = CommandStatus,
                        updated_at = DateTimeOffset.UtcNow.ToUnixTimeSeconds() });
                    lastState = DateTime.UtcNow;
                }
            }
            catch (Exception error)
            {
                string detail = error.GetType().Name + ": " + error.Message;
                if (LastCallError != detail) Trace("error", null, null, detail);
                LastCallError = detail;
                if (CommandStatus == "Processing") CommandStatus = "Failed";
                try { WriteState(new { ready = false, last_error = detail,
                    last_command_id = LastCommand, last_command_status = CommandStatus,
                    updated_at = DateTimeOffset.UtcNow.ToUnixTimeSeconds() }); } catch { }
            }
            Thread.Sleep(500);
        }
        watcher.Stop();
        if (OwnedCall != null) Control("stop", new { reason = "monitor_stopped" });
    }

    [MTAThread]
    public static int Main(string[] args)
    {
        try
        {
            SetProcessDPIAware();
            DirectoryPath = AppDomain.CurrentDomain.BaseDirectory;
            if (args.Length != 1) throw new InvalidOperationException("Controller generation is required");
            Generation = args[0];
            Token = File.ReadAllText(Path.Combine(DirectoryPath, "voice_control_token.txt")).Trim();
            // A restarted helper must never replay a previous outbound call.
            LastCommand = Text(Read("call-command.json"), "id", "");
            Run();
            return 0;
        }
        catch (Exception error)
        {
            Console.Error.WriteLine("Native call monitor failed: " + error.GetType().Name);
            return 1;
        }
    }
}
