using System;
using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Text;
using System.Threading;
using System.Windows.Forms;

internal static class Bootstrap
{
    private const int FooterSize = 32;

    [STAThread]
    private static int Main(string[] args)
    {
        bool check = args.Contains("--headless-import") || args.Contains("--check-setup");
        try
        {
#if INSTALLED_GAME
            string home = Path.Combine(Path.GetDirectoryName(Application.ExecutablePath), ".vpn3");
            string app = Path.Combine(home, "launcher");
            if (!File.Exists(Path.Combine(home, "game.json")) || !File.Exists(Path.Combine(app, "setup.pyw")))
                throw new FileNotFoundException("The game files are missing. Keep the executable in its installation folder.");
#if DIRECT_PLAY
            args = new[] { "--installed-game", "--direct-play" }.Concat(args).ToArray();
#else
            args = new[] { "--installed-game" }.Concat(args).ToArray();
#endif
#else
            string home = Environment.GetEnvironmentVariable("VPN3_PORTABLE_HOME");
            if (String.IsNullOrEmpty(home))
                home = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Vampire Night Export");
            home = Path.GetFullPath(home);
            Directory.CreateDirectory(home);
            string app = Unpack(home);
#endif
            var start = new ProcessStartInfo(Path.Combine(app, "python", check ? "python.exe" : "pythonw.exe"));
            string script = Path.Combine(app, "setup.pyw");
            start.Arguments = "-B " + Quote(script) + " " + String.Join(" ", args.Select(Quote));
            start.WorkingDirectory = app;
            start.UseShellExecute = false;
            start.CreateNoWindow = true;
            // Do not inherit settings for an unrelated Python installation.
            foreach (string key in start.EnvironmentVariables.Keys.Cast<string>().ToArray())
                if (key.StartsWith("PYTHON", StringComparison.OrdinalIgnoreCase))
                    start.EnvironmentVariables.Remove(key);
            start.EnvironmentVariables["VPN3_PORTABLE_HOME"] = home;
            start.EnvironmentVariables["TCL_LIBRARY"] = Path.Combine(app, "python", "tcl", "tcl8.6");
            start.EnvironmentVariables["TK_LIBRARY"] = Path.Combine(app, "python", "tcl", "tk8.6");
            using (Process child = Process.Start(start))
            {
                if (!check && !args.Contains("--direct-play"))
                    return 0;
                child.WaitForExit();
                return child.ExitCode;
            }
        }
        catch (Exception error)
        {
            if (check)
                Console.Error.WriteLine(error);
            else
                MessageBox.Show(error.Message, "Vampire Night Recomp", MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
    }

    private static string Unpack(string home)
    {
        using (var executable = File.OpenRead(Application.ExecutablePath))
        using (var reader = new BinaryReader(executable, Encoding.ASCII, true))
        {
            executable.Seek(-FooterSize, SeekOrigin.End);
            if (Encoding.ASCII.GetString(reader.ReadBytes(8)) != "VPN3ZIP1")
                throw new InvalidDataException("This launcher is missing its embedded files.");
            long start = reader.ReadInt64();
            string id = Encoding.ASCII.GetString(reader.ReadBytes(16));
            long length = executable.Length - start - FooterSize;
            if (start <= 0 || length <= 0 || id.Length != 16 || !id.All(Uri.IsHexDigit))
                throw new InvalidDataException("This launcher has an invalid package.");
            string app = Path.Combine(home, "app-" + id);
            using (var mutex = new Mutex(false, @"Local\VampireNightExport-" + id))
            {
                try { mutex.WaitOne(); }
                catch (AbandonedMutexException) { }
                try
                {
                    if (File.Exists(Path.Combine(app, ".complete")))
                        return app;
                    string stage = Path.Combine(home, ".extract-" + Guid.NewGuid().ToString("N"));
                    Directory.CreateDirectory(stage);
                    using (var zip = new ZipArchive(new PackageStream(executable, start, length), ZipArchiveMode.Read))
                    {
                        foreach (var entry in zip.Entries)
                        {
                            string output = Path.GetFullPath(Path.Combine(stage, entry.FullName));
                            if (!output.StartsWith(stage + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase))
                                throw new InvalidDataException("The package contains an invalid entry path.");
                            if (String.IsNullOrEmpty(entry.Name))
                                continue;
                            Directory.CreateDirectory(Path.GetDirectoryName(output));
                            using (var source = entry.Open())
                            using (var target = File.Open(output, FileMode.CreateNew, FileAccess.Write))
                                source.CopyTo(target);
                        }
                    }
                    File.WriteAllText(Path.Combine(stage, ".complete"), id);
                    MoveExtractedPackage(stage, app);
                    return app;
                }
                finally { mutex.ReleaseMutex(); }
            }
        }
    }

    private static void MoveExtractedPackage(string stage, string app)
    {
        // Windows file scanning can briefly hold a handle in the extracted directory.
        for (int attempt = 0; ; ++attempt)
        {
            try
            {
                Directory.Move(stage, app);
                return;
            }
            catch (Exception error)
            {
                int win32Code = error.HResult & 0xFFFF;
                bool temporary = (error is IOException || error is UnauthorizedAccessException) &&
                    (win32Code == 5 || win32Code == 32 || win32Code == 33);
                if (!temporary || attempt >= 11)
                    throw;
                Thread.Sleep(500);
            }
        }
    }

    private static string Quote(string argument)
    {
        var result = new StringBuilder("\"");
        int slashes = 0;
        foreach (char character in argument)
        {
            if (character == '\\')
            {
                slashes++;
                continue;
            }
            result.Append('\\', character == '"' ? slashes * 2 + 1 : slashes);
            result.Append(character);
            slashes = 0;
        }
        return result.Append('\\', slashes * 2).Append('"').ToString();
    }

    private sealed class PackageStream : Stream
    {
        private readonly Stream input;
        private readonly long start;
        private readonly long length;

        internal PackageStream(Stream input, long start, long length)
        {
            this.input = input;
            this.start = start;
            this.length = length;
            input.Position = start;
        }

        public override bool CanRead { get { return true; } }
        public override bool CanWrite { get { return false; } }
        public override bool CanSeek { get { return true; } }
        public override long Length { get { return length; } }
        public override long Position
        {
            get { return input.Position - start; }
            set { Seek(value, SeekOrigin.Begin); }
        }
        public override int Read(byte[] buffer, int offset, int count)
        {
            return input.Read(buffer, offset, (int)Math.Min(count, Math.Max(0, length - Position)));
        }
        public override long Seek(long offset, SeekOrigin origin)
        {
            long position = offset + (origin == SeekOrigin.Current ? Position : origin == SeekOrigin.End ? length : 0);
            if (position < 0)
                throw new IOException("Seek before embedded package.");
            input.Position = start + position;
            return position;
        }
        public override void Flush() { }
        public override void SetLength(long value) { throw new NotSupportedException(); }
        public override void Write(byte[] buffer, int offset, int count) { throw new NotSupportedException(); }
    }
}
