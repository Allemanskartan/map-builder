// Print the raw level and index tables of a Garmin .img, one JSON object per line (#243).
//
//   java -cp mkgmap.jar Levels243.java map.img
//
// ImgDump lists features, so it cannot show a level without features. mkgmap adds one such
// "inherited" level on top of the style's levels. This reads the tables themselves:
//   TRE  {"levels": [[level, bits, inherited, subdivisions], ...]}
//   DEM  {"dem": [[level, distance between points], ...]}
//   MDR  {"mdr": {"section": records, ...}}   search index
// and the size of every other subfile.
import java.io.ByteArrayOutputStream;
import java.nio.ByteBuffer;

import uk.me.parabola.imgfmt.fs.DirectoryEntry;
import uk.me.parabola.imgfmt.fs.FileSystem;
import uk.me.parabola.imgfmt.sys.ImgFS;

public class Levels243 {
    private static byte[] read(FileSystem fs, String file, int max) throws Exception {
        try (var ch = fs.open(file, "r")) {
            var out = new ByteArrayOutputStream();
            var buf = ByteBuffer.allocate(1 << 16);
            int n;
            while (out.size() < max && (n = ch.read(buf)) > 0) {
                out.write(buf.array(), 0, n);
                buf.clear();
            }
            return out.toByteArray();
        }
    }

    private static int u16(byte[] b, int i) {
        return (b[i] & 0xff) | (b[i + 1] & 0xff) << 8;
    }

    private static int u32(byte[] b, int i) {
        return u16(b, i) | u16(b, i + 2) << 16;
    }

    private static String levels(byte[] b) {
        int pos = u32(b, 0x21), end = pos + u32(b, 0x25);
        var s = new StringBuilder();
        for (; pos < end; pos += 4)
            s.append(s.isEmpty() ? "" : ",").append(String.format("[%d,%d,%b,%d]",
                b[pos] & 0x0f, b[pos + 1] & 0xff, (b[pos] & 0x80) != 0, u16(b, pos + 2)));
        return ",\"levels\":[" + s + "]";
    }

    private static String dem(byte[] b) {
        int count = u16(b, 0x19), size = u16(b, 0x1f), pos = u32(b, 0x21);
        var s = new StringBuilder();
        for (int i = 0; i < count; i++, pos += size)
            s.append(i > 0 ? "," : "").append(
                String.format("[%d,%d]", b[pos + 1] & 0xff, u32(b, pos + 0x30)));
        return ",\"dem\":[" + s + "]";
    }

    private static String mdr(byte[] b) {
        var s = new StringBuilder();
        for (int section : new int[] {1, 5, 7, 11}) { // tiles, cities, streets, POIs
            int p = 0x1d + (section - 1) * 14, record = u16(b, p + 8);
            s.append(s.isEmpty() ? "" : ",").append(String.format("\"%d\":%d", section,
                record == 0 ? 0 : u32(b, p + 4) / record));
        }
        return ",\"mdr\":{" + s + "}";
    }

    public static void main(String[] args) throws Exception {
        FileSystem fs = ImgFS.openFs(args[0]);
        try {
            for (DirectoryEntry e : fs.list()) {
                String ext = e.getExt(), file = e.getName() + "." + ext;
                String extra = switch (ext) {
                    case "TRE" -> levels(read(fs, file, Integer.MAX_VALUE));
                    case "DEM" -> dem(read(fs, file, Integer.MAX_VALUE));
                    case "MDR" -> mdr(read(fs, file, 1 << 12));
                    default -> "";
                };
                System.out.printf("{\"name\":\"%s\",\"ext\":\"%s\",\"bytes\":%d%s}%n",
                    e.getName(), ext, e.getSize(), extra);
            }
        } finally {
            fs.close();
        }
    }
}
