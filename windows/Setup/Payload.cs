using System;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Reflection;
using System.Text;

namespace SkyVoice;

/// <summary>
/// The files to install: a zip file that tools/build.py puts behind this program, followed by its
/// length (8 bytes) and a mark. If the program is signed, the signature comes after all that.
/// </summary>
sealed class Payload : IDisposable
{
    static readonly byte[] Mark = Encoding.ASCII.GetBytes("SKYVOICE");

    readonly ZipArchive archive;

    internal Payload(Stream stream) => archive = new ZipArchive(stream, ZipArchiveMode.Read);

    public long Size => archive.Entries.Sum(entry => entry.Length);

    /// <summary>The payload of this program, or null if it has none or a damaged one.</summary>
    public static Payload? Open() => Open(Assembly.GetExecutingAssembly().Location);

    internal static Payload? Open(string program)
    {
        var file = new FileStream(program, FileMode.Open, FileAccess.Read, FileShare.Read, 1 << 16);
        var end = new byte[16];
        var last = EndWithoutSignature(file);
        file.Position = last - end.Length;
        file.Read(end, 0, end.Length);
        if (!end.Skip(8).SequenceEqual(Mark))
        {
            file.Dispose();
            return null;
        }
        var length = BitConverter.ToInt64(end, 0);
        try
        {
            return new Payload(new Section(file, last - end.Length - length, length));
        }
        catch (Exception error) when (error is InvalidDataException or IOException or ArgumentException)
        {
            file.Dispose();
            return null;
        }
    }

    /// <summary>Where the signature starts, according to the program's header, or else the end of the file.</summary>
    static long EndWithoutSignature(FileStream file)
    {
        const int headerPosition = 0x3C, signatureEntry = 24 + 112 + 4 * 8;  // in a 64-bit program
        using var reader = new BinaryReader(file, Encoding.ASCII, true);
        file.Position = headerPosition;
        file.Position = reader.ReadInt32() + signatureEntry;
        var signature = reader.ReadUInt32();
        return signature == 0 ? file.Length : signature;
    }

    /// <summary>Write all files to a folder, reporting the bytes written so far.</summary>
    public void Extract(string folder, Action<long> report, Action check)
    {
        var root = Path.GetFullPath(folder) + Path.DirectorySeparatorChar;
        var buffer = new byte[1 << 18];
        long done = 0;
        foreach (var entry in archive.Entries)
        {
            var path = Path.GetFullPath(Path.Combine(root, entry.FullName));
            if (!path.StartsWith(root, StringComparison.OrdinalIgnoreCase)) throw new InvalidDataException(entry.FullName);
            Directory.CreateDirectory(Path.GetDirectoryName(path)!);
            using var source = entry.Open();
            using var target = File.Create(path);
            for (int count; (count = source.Read(buffer, 0, buffer.Length)) > 0;)
            {
                check();
                target.Write(buffer, 0, count);
                report(done += count);
            }
        }
    }

    public void Dispose() => archive.Dispose();

    /// <summary>A part of a file as a stream of its own.</summary>
    sealed class Section : Stream
    {
        readonly Stream file;
        readonly long start;

        public Section(Stream file, long start, long length)
        {
            (this.file, this.start, Length) = (file, start, length);
            file.Position = start;
        }

        public override long Length { get; }
        public override bool CanRead => true;
        public override bool CanSeek => true;
        public override bool CanWrite => false;

        public override long Position
        {
            get => file.Position - start;
            set => file.Position = start + value;
        }

        public override int Read(byte[] buffer, int offset, int count) =>
            file.Read(buffer, offset, (int)Math.Min(count, Length - Position));

        public override long Seek(long offset, SeekOrigin origin) => Position = origin switch
        {
            SeekOrigin.Begin => offset,
            SeekOrigin.Current => Position + offset,
            _ => Length + offset,
        };

        public override void Flush() { }
        public override void SetLength(long value) => throw new NotSupportedException();
        public override void Write(byte[] buffer, int offset, int count) => throw new NotSupportedException();

        protected override void Dispose(bool disposing)
        {
            if (disposing) file.Dispose();
            base.Dispose(disposing);
        }
    }
}
