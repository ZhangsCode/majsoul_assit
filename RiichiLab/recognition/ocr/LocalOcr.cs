// Reads one base64-encoded PNG per line. No desktop access or image files.
using System;
using System.IO;
using System.Text;
using System.Collections.Generic;
using System.Web.Script.Serialization;
using Windows.Globalization;
using Windows.Graphics.Imaging;
using Windows.Media.Ocr;
using Windows.Storage.Streams;
using Windows.Foundation;

internal class LocalOcr
{
    static readonly JavaScriptSerializer json = new JavaScriptSerializer();
    static T Wait<T>(IAsyncOperation<T> task)
    {
        var done = new System.Threading.Tasks.TaskCompletionSource<bool>();
        task.Completed = (op,status) => done.TrySetResult(true);
        if (!done.Task.Wait(8000)) { task.Cancel(); throw new TimeoutException(); }
        return task.GetResults();
    }

    static string Read(OcrEngine engine, string line)
    {
        if (engine == null) return "{\"words\":[],\"error\":\"zh-CN unavailable\"}";
        if (line.Length > 8388608) throw new ArgumentException();
        byte[] png = Convert.FromBase64String(line);
        if (png.Length < 24 || png[0] != 137 || png[1] != 80 || png[2] != 78 || png[3] != 71)
            throw new FormatException();
        using (var stream = new InMemoryRandomAccessStream()) {
            using (var writer = new DataWriter(stream)) {
                writer.WriteBytes(png);
                Wait<uint>(writer.StoreAsync());
                writer.DetachStream();
            }
            stream.Seek(0);
            var decoder = Wait(BitmapDecoder.CreateAsync(BitmapDecoder.PngDecoderId, stream));
            if (decoder.PixelWidth > OcrEngine.MaxImageDimension || decoder.PixelHeight > OcrEngine.MaxImageDimension)
                throw new ArgumentOutOfRangeException();
            using (var bitmap = Wait(decoder.GetSoftwareBitmapAsync(BitmapPixelFormat.Bgra8,
                BitmapAlphaMode.Ignore))) {
                var result = Wait(engine.RecognizeAsync(bitmap));
                var words = new List<object>();
                foreach (var ln in result.Lines) foreach (var token in ln.Words) {
                    var r = token.BoundingRect;
                    words.Add(new {text=token.Text, x=(int)r.X, y=(int)r.Y, w=(int)r.Width, h=(int)r.Height});
                }
                return json.Serialize(new {words=words});
            }
        }
    }
    [MTAThread]
    static void Main()
    {
        var utf8 = new UTF8Encoding(false);
        using (var input = new StreamReader(Console.OpenStandardInput(), utf8))
        using (var output = new StreamWriter(Console.OpenStandardOutput(), utf8)) {
            output.AutoFlush = true;
            OcrEngine engine = null;
            try { engine = OcrEngine.TryCreateFromLanguage(new Language("zh-CN")); }
            catch (Exception) {}
            string line;
            while ((line = input.ReadLine()) != null) {
                string reply;
                try { reply = Read(engine,line); }
                catch (Exception e) { reply = json.Serialize(new { words = new object[0], error = e.GetType().Name }); }
                output.WriteLine(reply);
            }
        }
    }
}
