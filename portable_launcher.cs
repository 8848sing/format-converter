// portable_launcher.cs — 单文件便携启动器（.NET Framework 4.x，系统自带）
// 结构：[本启动器][payload.zip][footer]
// 首次运行把 payload 解到 %LOCALAPPDATA%\FormatConverter\runtime-<摘要>，
// 之后直接复用；主程序通过 FC_BASE_DIR / FC_TOOLS_DIR 感知真实 exe 与工具目录。

using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.IO.Compression;
using System.Text;
using System.Windows.Forms;

static class PortableLauncher
{
    const int FooterSize = 56; // 8 magic + 8 offset + 8 length + 32 digest
    const string Magic = "FCPORT1\0";
    const string CoreRelative = @"app\format-converter.exe";

    sealed class Footer
    {
        public long Offset;
        public long Length;
        public string Digest;
    }

    [STAThread]
    static int Main()
    {
        try
        {
            return Run();
        }
        catch (Exception ex)
        {
            ShowError("启动失败：" + ex.Message);
            return 1;
        }
    }

    static int Run()
    {
        string exe = Process.GetCurrentProcess().MainModule.FileName;
        Footer footer = ReadFooter(exe);
        if (footer == null)
        {
            ShowError("这个 exe 不完整：没有找到内置工具数据。请重新下载完整的单文件版本。");
            return 1;
        }

        string root = CacheDir(footer.Digest);
        string core = Path.Combine(root, CoreRelative);
        string ready = Path.Combine(root, ".ready");
        bool valid = File.Exists(ready)
            && File.Exists(core)
            && ReadText(ready).Trim() == footer.Digest;

        if (!valid)
        {
            try
            {
                Extract(exe, footer, root);
            }
            catch (Exception ex)
            {
                ShowError("解压内置工具失败：" + ex.Message
                    + "\r\n\r\n请确认系统盘有 2 GB 以上空闲空间；"
                    + "也可以用环境变量 FC_RUNTIME_DIR 指定解压位置。");
                return 1;
            }
        }

        if (!File.Exists(core))
        {
            ShowError("内置主程序缺失，请重新下载完整的单文件版本。");
            return 1;
        }

        string baseDir = Path.GetDirectoryName(exe);
        return Launch(core, root, baseDir);
    }

    static Footer ReadFooter(string exe)
    {
        using (FileStream fs = new FileStream(exe, FileMode.Open, FileAccess.Read, FileShare.Read))
        {
            long size = fs.Length;
            if (size < FooterSize) return null;

            // 未签名：footer 正好在文件末尾。
            fs.Seek(-FooterSize, SeekOrigin.End);
            byte[] tail = new byte[FooterSize];
            ReadExact(fs, tail, FooterSize);
            Footer footer = ParseFooter(tail, 0, size);
            if (footer != null) return footer;

            // 已签名：Authenticode 证书表会追加在 footer 之后，
            // 从末尾向前扫描 1 MB 找到最后一个合法 footer。
            int window = (int)Math.Min(size - FooterSize, 1024 * 1024);
            long start = size - FooterSize - window;
            byte[] buffer = new byte[window + FooterSize];
            fs.Seek(start, SeekOrigin.Begin);
            ReadExact(fs, buffer, buffer.Length);
            for (int i = window; i >= 0; i--)
            {
                footer = ParseFooter(buffer, i, size);
                if (footer != null) return footer;
            }
            return null;
        }
    }

    static Footer ParseFooter(byte[] buffer, int index, long size)
    {
        if (index < 0 || index + FooterSize > buffer.Length) return null;
        string magic = Encoding.ASCII.GetString(buffer, index, 8);
        if (magic != Magic) return null;
        long offset = BitConverter.ToInt64(buffer, index + 8);
        long length = BitConverter.ToInt64(buffer, index + 16);
        string digest = Encoding.ASCII.GetString(buffer, index + 24, 32).Trim();
        if (offset <= 0 || length <= 0 || offset + length > size - FooterSize) return null;
        Footer footer = new Footer();
        footer.Offset = offset;
        footer.Length = length;
        footer.Digest = digest;
        return footer;
    }

    static string CacheDir(string digest)
    {
        string custom = Environment.GetEnvironmentVariable("FC_RUNTIME_DIR");
        string baseDir;
        if (!string.IsNullOrEmpty(custom))
        {
            baseDir = custom;
        }
        else
        {
            baseDir = Path.Combine(
                Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                "FormatConverter");
        }
        string key = digest.Length >= 12 ? digest.Substring(0, 12) : digest;
        return Path.Combine(baseDir, "runtime-" + key);
    }

    static void Extract(string exe, Footer footer, string root)
    {
        string parent = Path.GetDirectoryName(root);
        Directory.CreateDirectory(parent);
        string staging = root + ".tmp" + Process.GetCurrentProcess().Id;
        if (Directory.Exists(staging)) Directory.Delete(staging, true);
        Directory.CreateDirectory(staging);

        using (FileStream fs = new FileStream(exe, FileMode.Open, FileAccess.Read, FileShare.Read))
        using (SliceStream slice = new SliceStream(fs, footer.Offset, footer.Length))
        using (ZipArchive archive = new ZipArchive(slice, ZipArchiveMode.Read))
        {
            long total = 0;
            foreach (ZipArchiveEntry entry in archive.Entries) total += entry.Length;
            if (total <= 0) total = 1;

            ProgressForm form = new ProgressForm();
            form.Show();
            Application.DoEvents();
            long done = 0;
            long lastTick = 0;
            try
            {
                foreach (ZipArchiveEntry entry in archive.Entries)
                {
                    string name = entry.FullName.Replace('/', '\\');
                    if (name.EndsWith("\\"))
                    {
                        Directory.CreateDirectory(SafePath(staging, name));
                        continue;
                    }
                    string target = SafePath(staging, name);
                    Directory.CreateDirectory(Path.GetDirectoryName(target));
                    using (Stream source = entry.Open())
                    using (FileStream sink = new FileStream(target, FileMode.Create, FileAccess.Write, FileShare.None, 1048576))
                    {
                        CopyStream(source, sink);
                    }
                    done += entry.Length;
                    if (done - lastTick > 16L * 1024 * 1024)
                    {
                        form.UpdateProgress(done, total, entry.FullName);
                        lastTick = done;
                        Application.DoEvents();
                    }
                }
                form.UpdateProgress(total, total, "完成");
            }
            finally
            {
                form.Close();
            }
        }

        File.WriteAllText(Path.Combine(staging, ".ready"), footer.Digest, Encoding.ASCII);
        if (Directory.Exists(root))
        {
            try { Directory.Delete(root, true); }
            catch { /* 旧缓存被占用时保留，改用新目录 */ }
        }
        try
        {
            Directory.Move(staging, root);
        }
        catch
        {
            if (!Directory.Exists(root))
            {
                throw;
            }
            Directory.Delete(staging, true);
        }
    }

    static string SafePath(string root, string relative)
    {
        string full = Path.GetFullPath(Path.Combine(root, relative));
        string prefix = Path.GetFullPath(root) + Path.DirectorySeparatorChar;
        if (!full.StartsWith(prefix, StringComparison.OrdinalIgnoreCase))
        {
            throw new Exception("压缩包路径异常：" + relative);
        }
        return full;
    }

    static void CopyStream(Stream source, Stream sink)
    {
        byte[] buffer = new byte[1048576];
        while (true)
        {
            int read = source.Read(buffer, 0, buffer.Length);
            if (read <= 0) break;
            sink.Write(buffer, 0, read);
        }
    }

    static string ReadText(string path)
    {
        return File.ReadAllText(path, Encoding.ASCII);
    }

    static void ReadExact(Stream stream, byte[] buffer, int count)
    {
        int offset = 0;
        while (offset < count)
        {
            int read = stream.Read(buffer, offset, count - offset);
            if (read <= 0) throw new EndOfStreamException();
            offset += read;
        }
    }

    static int Launch(string core, string root, string baseDir)
    {
        ProcessStartInfo info = new ProcessStartInfo();
        info.FileName = core;
        info.WorkingDirectory = root;
        info.UseShellExecute = false;
        info.EnvironmentVariables["FC_BASE_DIR"] = baseDir;
        info.EnvironmentVariables["FC_TOOLS_DIR"] = Path.Combine(root, "tools");

        string[] args = Environment.GetCommandLineArgs();
        StringBuilder command = new StringBuilder();
        for (int index = 1; index < args.Length; index++)
        {
            if (command.Length > 0) command.Append(' ');
            command.Append(Quote(args[index]));
        }
        info.Arguments = command.ToString();

        Process process = Process.Start(info);
        if (args.Length > 1)
        {
            process.WaitForExit();
            return process.ExitCode;
        }
        return 0;
    }

    static string Quote(string value)
    {
        if (value.Length > 0 && value.IndexOfAny(new char[] { ' ', '\t', '"' }) < 0)
        {
            return value;
        }
        return "\"" + value.Replace("\"", "\\\"") + "\"";
    }

    static void ShowError(string message)
    {
        MessageBox.Show(message, "格式转换工具", MessageBoxButtons.OK, MessageBoxIcon.Error);
    }

    sealed class SliceStream : Stream
    {
        private readonly FileStream _inner;
        private readonly long _offset;
        private readonly long _length;
        private long _position;

        public SliceStream(FileStream inner, long offset, long length)
        {
            _inner = inner;
            _offset = offset;
            _length = length;
            _position = 0;
        }

        public override bool CanRead { get { return true; } }
        public override bool CanSeek { get { return true; } }
        public override bool CanWrite { get { return false; } }
        public override long Length { get { return _length; } }

        public override long Position
        {
            get { return _position; }
            set { _position = Math.Max(0, Math.Min(_length, value)); }
        }

        public override int Read(byte[] buffer, int offset, int count)
        {
            long remain = _length - _position;
            if (remain <= 0) return 0;
            int want = (int)Math.Min((long)count, remain);
            _inner.Position = _offset + _position;
            int read = _inner.Read(buffer, offset, want);
            _position += read;
            return read;
        }

        public override long Seek(long offset, SeekOrigin origin)
        {
            long target;
            if (origin == SeekOrigin.Begin) target = offset;
            else if (origin == SeekOrigin.Current) target = _position + offset;
            else target = _length + offset;
            _position = Math.Max(0, Math.Min(_length, target));
            return _position;
        }

        public override void Flush() { }
        public override void SetLength(long value) { throw new NotSupportedException(); }
        public override void Write(byte[] buffer, int offset, int count) { throw new NotSupportedException(); }
    }

    sealed class ProgressForm : Form
    {
        private readonly ProgressBar _bar;
        private readonly Label _detail;

        public ProgressForm()
        {
            Text = "格式转换工具 · 首次启动";
            ClientSize = new Size(520, 170);
            StartPosition = FormStartPosition.CenterScreen;
            FormBorderStyle = FormBorderStyle.FixedDialog;
            MaximizeBox = false;
            MinimizeBox = false;
            ShowInTaskbar = true;
            TopMost = true;
            BackColor = Color.FromArgb(11, 16, 26);

            Label title = new Label();
            title.Text = "正在准备内置工具";
            title.Font = new Font("Microsoft YaHei UI", 14F, FontStyle.Bold);
            title.ForeColor = Color.FromArgb(243, 246, 252);
            title.AutoSize = true;
            title.Location = new Point(26, 20);
            Controls.Add(title);

            Label hint = new Label();
            hint.Text = "FFmpeg 与 LibreOffice 已内嵌在 exe 里，只需解压这一次。";
            hint.ForeColor = Color.FromArgb(132, 145, 168);
            hint.AutoSize = true;
            hint.Location = new Point(28, 54);
            Controls.Add(hint);

            _bar = new ProgressBar();
            _bar.Minimum = 0;
            _bar.Maximum = 100;
            _bar.Value = 0;
            _bar.Location = new Point(28, 92);
            _bar.Size = new Size(464, 18);
            Controls.Add(_bar);

            _detail = new Label();
            _detail.Text = "0%";
            _detail.ForeColor = Color.FromArgb(199, 208, 224);
            _detail.AutoSize = true;
            _detail.Location = new Point(28, 120);
            Controls.Add(_detail);
        }

        public void UpdateProgress(long done, long total, string name)
        {
            int percent = total <= 0 ? 100 : (int)Math.Min(100, done * 100 / total);
            _bar.Value = percent;
            _detail.Text = string.Format("{0}%   {1}", percent, name);
            Application.DoEvents();
        }
    }
}
