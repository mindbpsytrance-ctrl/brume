import java.lang.reflect.Constructor;
import java.lang.reflect.Field;
import java.lang.reflect.InvocationTargetException;
import java.lang.reflect.Method;
import java.lang.reflect.Modifier;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;

/**
 * Runs the pinned Bitwig 6.1.3 Nitro front end, including semantic analysis,
 * on plain-text sources without launching the application.
 *
 * Usage: java -DinstallationRoot=<Bitwig dir> -cp <probe>:<bitwig.jar>:<libs.jar>
 *        [-Dnitro.llvm.output=<temporary directory>] NitroSemanticProbe <source.nitro>...
 *
 * Every source is analysed on its own, one after another. Bitwig analyses the
 * cores of a device in parallel, and a cold parallel analysis can fail with
 * "Recursion in semantic analysis"; a serial run reports only source defects.
 * Output: one line per source, "OK<TAB>path" or "ERROR<TAB>path<TAB>message".
 * Host context such as the connected channel count is not modelled, so a
 * failing static_assert is context-dependent rather than a source defect.
 * The obfuscated entry points below are bound to the pinned JAR hash.
 */
public class NitroLL {
    public static void main(String[] args) throws Exception {
        Class<?> flags = Class.forName("com.bitwig.nitro.blr");
        Object noFlags = flags.getConstructors()[0].newInstance(
            false, false, false, false, false, false, false, false, false, false, false, false);
        // Compiler settings: revision, chunk size, block size, sample rate,
        // oversampling factor, FFT order, ..., zero-init, absolute paths, flags.
        // A 1024-frame chunk turned audio ports into f32<1024> and rejected the
        // host-accepted Growl and Normalizer sources; 32 accepts them.
        Object settings = Class.forName("com.bitwig.nitro.Hvv").getConstructors()[0]
            .newInstance(0, Integer.getInteger("chunk",32), Integer.getInteger("block",1), Integer.getInteger("sr",48000), 1.0, 0, 0, false, false, noFlags);

        // Plain-text code source of a Nitro atom. Its outer atom is only used
        // for identity, so an unconstructed instance is sufficient.
        Field unsafeField = Class.forName("sun.misc.Unsafe").getDeclaredField("theUnsafe");
        unsafeField.setAccessible(true);
        Object unsafe = unsafeField.get(null);
        Object atom = unsafe.getClass().getMethod("allocateInstance", Class.class)
            .invoke(unsafe, Class.forName("TLG"));
        Constructor<?> textSource = Class.forName(System.getProperty("textsrc","bjh")).getDeclaredConstructors()[0];
        textSource.setAccessible(true);

        Class<?> codeSource = Class.forName("com.bitwig.nitro.vP2");
        Method compile = null;
        for (Method method : Class.forName("com.bitwig.nitro.tIb").getDeclaredMethods()) {
            Class<?>[] types = method.getParameterTypes();
            if (Modifier.isStatic(method.getModifiers()) && types.length == 8
                    && types[0] == String.class && types[1] == codeSource) {
                compile = method;
            }
        }
        if (compile == null) {
            throw new IllegalStateException("Nitro compile entry point not found in this JAR");
        }
        compile.setAccessible(true);

        String llvmOutput = System.getProperty("nitro.llvm.output");
        for (int index = 0; index < args.length; index++) {
            String path = Path.of(args[index]).toAbsolutePath().toString().replace('\\', '/');
            try {
                Object source = textSource.newInstance(atom, Files.readAllBytes(Path.of(path)), path);
                Object compiled = compile.invoke(null, path, source, settings,
                    new ArrayList<>(), new ArrayList<>(), new ArrayList<>(), new ArrayList<>(), path);
                if (llvmOutput != null) {
                    String ir = findIr(compiled, 0, new java.util.IdentityHashMap<>());
                    if (ir == null) throw new IllegalStateException("no LLVM IR found in " + compiled.getClass());
                    Files.writeString(Path.of(llvmOutput, Path.of(path).getFileName().toString().replace(".nitro", ".ll")), ir);
                }
                System.out.println("OK\t" + path);
            } catch (InvocationTargetException failure) {
                Throwable cause = failure.getCause();
                // The compiler wraps front-end errors; report the innermost message.
                while (cause.getCause() != null && cause.getCause() != cause) {
                    cause = cause.getCause();
                }
                String message = String.valueOf(cause.getMessage()).replace('\n', ' ').replace('\t', ' ');
                System.out.println("ERROR\t" + path + "\t" + cause.getClass().getSimpleName() + ": " + message);
            }
        }
    }

    // Depth-limited reflective search for a String holding LLVM IR ("define ").
    static String findIr(Object o, int depth, java.util.IdentityHashMap<Object, Boolean> seen) throws Exception {
        if (o == null || depth > 4 || seen.containsKey(o)) return null;
        seen.put(o, true);
        if (o instanceof String) { String s = (String) o; return (s.contains("define ") && s.length() > 200) ? s : null; }
        if (o instanceof byte[]) { String s = new String((byte[]) o, java.nio.charset.StandardCharsets.ISO_8859_1); return s.contains("define ") ? s : null; }
        Class<?> c = o.getClass();
        if (c.isPrimitive() || c.getName().startsWith("java.lang.") || c.isArray()) return null;
        for (Class<?> k = c; k != null && k != Object.class; k = k.getSuperclass()) {
            for (Field f : k.getDeclaredFields()) {
                if (Modifier.isStatic(f.getModifiers()) || f.getType().isPrimitive()) continue;
                try { f.setAccessible(true); } catch (RuntimeException e) { continue; }
                String r = findIr(f.get(o), depth + 1, seen);
                if (r != null) { System.err.println("IR in " + k.getName() + "." + f.getName()); return r; }
            }
        }
        return null;
    }
}
