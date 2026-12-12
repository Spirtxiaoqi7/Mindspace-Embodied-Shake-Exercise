using System.Drawing.Drawing2D;
using System.Reflection;

namespace Mese.Desktop;

internal sealed class Splash : Control
{
    private readonly Bitmap? cover;
    private readonly Font mono = new("Consolas", 10, FontStyle.Bold);
    private readonly Font label = new("Microsoft YaHei UI", 10);
    private readonly Color ink = Color.FromArgb(34, 43, 43);
    private readonly Color accent = Color.FromArgb(218, 91, 40);
    private readonly System.Windows.Forms.Timer timer = new() { Interval = 24 };
    private double position;
    private double target;
    private Rectangle progressArea;
    private string status = "准备研究工作台";

    internal Splash()
    {
        Dock = DockStyle.Fill;
        BackColor = Color.FromArgb(247, 245, 239);
        DoubleBuffered = true;
        ResizeRedraw = true;
        using var resource = Assembly.GetExecutingAssembly().GetManifestResourceStream("MESE.Cover");
        if (resource is not null)
        {
            using var image = Image.FromStream(resource);
            cover = new Bitmap(image);
        }
        timer.Tick += (_, _) =>
        {
            position += .1 * (target - position);
            if (Math.Abs(target - position) < .001)
                timer.Stop();
            if (progressArea.IsEmpty)
                Invalidate();
            else
                Invalidate(progressArea);
        };
    }

    internal void UpdateStage(double fraction, string message)
    {
        target = Math.Clamp(fraction, 0, 1);
        status = message;
        if (!timer.Enabled)
            timer.Start();
    }

    protected override void OnPaint(PaintEventArgs e)
    {
        base.OnPaint(e);
        var g = e.Graphics;
        g.InterpolationMode = InterpolationMode.HighQualityBicubic;
        float scale = DeviceDpi / 96f;
        int width = (int)Math.Min(Math.Min(ClientSize.Width * .78, 1140 * scale),
                                  Math.Max(1, ClientSize.Height - 170 * scale) * 2.5);
        int height = (int)(width * .4);
        int x = (ClientSize.Width - width) / 2;
        int y = (ClientSize.Height - height) / 2 - (int)(10 * scale);
        var art = new Rectangle(x, y, width, height);
        if (width <= 0 || height <= 0)
            return;
        if (e.ClipRectangle.IntersectsWith(art))
        {
            if (cover is not null)
                g.DrawImage(cover, art);
            else
            {
                using var wordmark = new Font("Segoe UI", 48, FontStyle.Bold);
                TextRenderer.DrawText(g, "MESE.", wordmark, art, ink,
                    TextFormatFlags.HorizontalCenter | TextFormatFlags.VerticalCenter);
            }
        }

        void Caption(string value, Font font, Color color, int top, bool right = false)
        {
            TextRenderer.DrawText(g, value, font, new Rectangle(x, top, width, (int)(32 * scale)),
                color, TextFormatFlags.NoPadding | TextFormatFlags.VerticalCenter |
                (right ? TextFormatFlags.Right : TextFormatFlags.Left));
        }

        int heading = y - (int)(44 * scale);
        Caption("MINDSPACE   /   EMBODIED INTELLIGENCE", mono, ink, heading);
        Caption("RESEARCH   01", mono, accent, heading, true);
        int bar = art.Bottom + (int)(24 * scale);
        progressArea = new Rectangle(x - 2, bar - 2, width + 4, (int)(48 * scale));
        using var track = new SolidBrush(Color.FromArgb(222, 221, 214));
        using var fill = new SolidBrush(accent);
        g.FillRectangle(track, x, bar, width, 3 * scale);
        g.FillRectangle(fill, x, bar, (int)(width * position), 3 * scale);
        Caption(status, label, ink, bar + (int)(8 * scale));
        Caption($"{position * 100:00}%", mono, ink, bar + (int)(8 * scale), true);
    }

    protected override void Dispose(bool disposing)
    {
        if (disposing)
        {
            timer.Dispose();
            mono.Dispose();
            label.Dispose();
            cover?.Dispose();
        }
        base.Dispose(disposing);
    }
}
