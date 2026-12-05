using System;
using System.Diagnostics;
using System.Drawing;
using System.Globalization;
using System.IO;
using System.Windows.Forms;

internal static class DisplayTest
{
    private const string Title = "Vampire Night Recomp Display Test";

    [STAThread]
    private static void Main()
    {
        Application.EnableVisualStyles();
        try
        {
            var package = AppDomain.CurrentDomain.BaseDirectory;
            var installation = FindInstallation(package);
            if (installation == null)
                return;
            var mode = ChooseMode();
            if (mode == null)
                return;

            var stamp = DateTime.Now.ToString("yyyyMMdd-HHmmss-fff", CultureInfo.InvariantCulture);
            var report = Path.Combine(package, "Test Logs", stamp + "-" + mode);
            Directory.CreateDirectory(report);
            var log = Path.Combine(report, "display-test.log");
            var python = Path.Combine(installation, ".vpn3", "launcher", "python", "pythonw.exe");
            var start = new ProcessStartInfo(python)
            {
                Arguments = "-B " + Quote(Path.Combine(package, "run-display-test.py")) + " " +
                    Quote(installation) + " " + mode + " " + Quote(report),
                WorkingDirectory = package,
                UseShellExecute = false,
                CreateNoWindow = true
            };
            using (var child = Process.Start(start))
            {
                child.WaitForExit();
                if (child.ExitCode != 0)
                {
                    var message = File.Exists(log) ? File.ReadAllText(log) : "The game did not start.";
                    if (message.Length > 800)
                        message = message.Substring(message.Length - 800);
                    MessageBox.Show(message, Title, MessageBoxButtons.OK, MessageBoxIcon.Error);
                }
            }
            if (MessageBox.Show("Open the test log folder?\n\n" + report, Title,
                MessageBoxButtons.YesNo, MessageBoxIcon.Information) == DialogResult.Yes)
                Process.Start(report);
        }
        catch (Exception error)
        {
            MessageBox.Show(error.Message, Title, MessageBoxButtons.OK, MessageBoxIcon.Error);
        }
    }

    private static string Quote(string value)
    {
        return "\"" + value + (value.EndsWith("\\", StringComparison.Ordinal) ? "\\" : "") + "\"";
    }

    private static bool IsInstalled(string folder)
    {
        var data = Path.Combine(folder, ".vpn3");
        return File.Exists(Path.Combine(data, "game.json")) &&
            File.Exists(Path.Combine(data, "launcher", "python", "pythonw.exe"));
    }

    private static string FindInstallation(string package)
    {
        if (IsInstalled(package))
            return package;
        using (var picker = new FolderBrowserDialog())
        {
            picker.Description = "Select the folder containing Vampire Night Recomp.exe.";
            picker.ShowNewFolderButton = false;
            while (picker.ShowDialog() == DialogResult.OK)
            {
                if (IsInstalled(picker.SelectedPath))
                    return picker.SelectedPath;
                MessageBox.Show("Choose the folder where the Windows Recomp is already installed.", Title,
                    MessageBoxButtons.OK, MessageBoxIcon.Warning);
            }
            return null;
        }
    }

    private static string ChooseMode()
    {
        using (var dialog = new Form())
        {
            dialog.Text = Title;
            dialog.StartPosition = FormStartPosition.CenterScreen;
            dialog.ClientSize = new Size(420, 116);
            dialog.FormBorderStyle = FormBorderStyle.FixedDialog;
            dialog.AutoScaleMode = AutoScaleMode.Font;
            dialog.MaximizeBox = false;
            dialog.MinimizeBox = false;
            var explanation = new Label
            {
                Text = "Start with Isolated Window. Use Original Window to compare with the current release.",
                Location = new Point(14, 14),
                Size = new Size(392, 42)
            };
            var isolated = new Button { Text = "Isolated Window", DialogResult = DialogResult.OK,
                Location = new Point(14, 67), Size = new Size(132, 32) };
            var original = new Button { Text = "Original Window", DialogResult = DialogResult.No,
                Location = new Point(153, 67), Size = new Size(132, 32) };
            var cancel = new Button { Text = "Cancel", DialogResult = DialogResult.Cancel,
                Location = new Point(292, 67), Size = new Size(114, 32) };
            dialog.Controls.AddRange(new Control[] { explanation, isolated, original, cancel });
            dialog.AcceptButton = isolated;
            dialog.CancelButton = cancel;
            var choice = dialog.ShowDialog();
            return choice == DialogResult.OK ? "isolated" : choice == DialogResult.No ? "original" : null;
        }
    }
}
