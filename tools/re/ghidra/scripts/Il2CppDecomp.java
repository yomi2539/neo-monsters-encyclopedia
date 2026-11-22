/* Ghidra postScript: batch-decompile functions to pseudo-C/C++ files.
 *
 * Usage:
 *   Il2CppDecomp.java <outputDir> <pattern> [<pattern>...]
 *
 *   <outputDir>  directory for .c files (created if missing)
 *   <pattern>    substring matched against function names (case-insensitive).
 *                Functions are grouped by their class prefix (name up to "$$"),
 *                one file per class: <outputDir>/<Class>.c
 *   -exact       treat each pattern as an exact class name (a trailing "$$" is
 *                ignored). Use this for generated class lists: a substring like
 *                "Damage" would otherwise match hundreds of unrelated classes.
 * A special pattern "-list" only writes an index of matching functions without decompiling.
 *
 * Example:
 *   Il2CppDecomp.java decompiled/main DamageCalc SkillData
 */
import java.io.BufferedWriter;
import java.io.File;
import java.io.FileWriter;
import java.io.IOException;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.TreeMap;

import ghidra.app.decompiler.DecompInterface;
import ghidra.app.decompiler.DecompileOptions;
import ghidra.app.decompiler.DecompileResults;
import ghidra.app.script.GhidraScript;
import ghidra.program.model.listing.Function;

public class Il2CppDecomp extends GhidraScript {

	@Override
	public void run() throws Exception {
		String[] args = getScriptArgs();
		if (args.length < 2) {
			printerr("Usage: Il2CppDecomp.java <outputDir> <pattern> [...]   (-list = index only, -exact = exact class names)");
			return;
		}
		File outDir = new File(args[0]);
		boolean listOnly = false;
		boolean exact = false;
		List<String> patterns = new ArrayList<>();
		for (int i = 1; i < args.length; i++) {
			if ("-list".equalsIgnoreCase(args[i])) {
				listOnly = true;
			}
			else if ("-exact".equalsIgnoreCase(args[i])) {
				exact = true;
			}
			else {
				patterns.add(args[i].toLowerCase());
			}
		}
		if (exact) {
			List<String> stripped = new ArrayList<>();
			for (String p : patterns) {
				stripped.add(p.endsWith("$$") ? p.substring(0, p.length() - 2) : p);
			}
			patterns = stripped;
		}
		Set<String> exactSet = exact ? new HashSet<>(patterns) : null;
		if (!outDir.exists() && !outDir.mkdirs()) {
			printerr("Cannot create output dir: " + outDir);
			return;
		}

		// ---- collect matches -------------------------------------------------
		Map<String, List<Function>> byClass = new HashMap<>();
		long scanned = 0, matched = 0;
		for (Function f : currentProgram.getFunctionManager().getFunctions(true)) {
			scanned++;
			String name = f.getName().toLowerCase();
			String cls = classOf(f.getName());
			boolean hit = exact ? exactSet.contains(cls.toLowerCase()) : false;
			if (!exact) {
				for (String p : patterns) {
					if (name.contains(p)) {
						hit = true;
						break;
					}
				}
			}
			if (hit) {
				matched++;
				byClass.computeIfAbsent(cls, k -> new ArrayList<>()).add(f);
			}
		}
		println("[Il2CppDecomp] scanned " + scanned + " functions, matched " + matched +
				" in " + byClass.size() + " classes");

		// ---- index file ------------------------------------------------------
		try (BufferedWriter idx = new BufferedWriter(new FileWriter(new File(outDir, "_index.txt")))) {
			idx.write("# pattern(s): " + patterns + "\n");
			idx.write("# total matched: " + matched + "\n");
			for (Map.Entry<String, List<Function>> e : new TreeMap<>(byClass).entrySet()) {
				idx.write(e.getKey() + "\t" + e.getValue().size() + "\n");
				for (Function f : e.getValue()) {
					idx.write("    " + f.getEntryPoint() + "  " + f.getName() + "\n");
				}
			}
		}

		if (listOnly) {
			println("[Il2CppDecomp] -list mode: wrote _index.txt only");
			return;
		}

		// ---- decompile per class ---------------------------------------------
		DecompInterface di = new DecompInterface();
		DecompileOptions opts = new DecompileOptions();
		opts.setMaxPayloadMBytes(128);
		di.setOptions(opts);
		di.toggleSyntaxTree(true);
		di.openProgram(currentProgram);

		long done = 0, failed = 0;
		for (Map.Entry<String, List<Function>> e : byClass.entrySet()) {
			File outFile = new File(outDir, sanitize(e.getKey()) + ".c");
			try (BufferedWriter w = new BufferedWriter(new FileWriter(outFile))) {
				w.write("// Decompiled by Ghidra from libil2cpp.so (Neo Monsters 3.2.2)\n");
				w.write("// Class: " + e.getKey() + "  (" + e.getValue().size() + " functions)\n\n");
				for (Function f : e.getValue()) {
					monitor.setMessage("Decompiling " + f.getName());
					int perFunctionTimeoutSecs = Integer.getInteger("decomp.timeout", 300);
					DecompileResults res = di.decompileFunction(f, perFunctionTimeoutSecs, monitor);
					w.write("// ==== " + f.getName() + "  @ " + f.getEntryPoint() + " ====\n");
					if (res != null && res.decompileCompleted()) {
						w.write(res.getDecompiledFunction().getC());
						done++;
					}
					else {
						String why = res == null ? "null result"
								: (res.getErrorMessage() == null ? "timeout" : res.getErrorMessage());
						w.write("// FAILED to decompile: " + why + "\n\n");
						failed++;
					}
					w.write("\n");
				}
			}
			catch (IOException io) {
				printerr("Write failed for " + outFile + ": " + io.getMessage());
			}
			println("[Il2CppDecomp] " + e.getKey() + " -> " + outFile.getName());
		}
		di.dispose();

		println("[Il2CppDecomp] DONE. decompiled=" + done + " failed=" + failed +
				" outDir=" + outDir.getAbsolutePath());
	}

	private static String classOf(String name) {
		int i = name.indexOf("$$");
		return i > 0 ? name.substring(0, i) : "_global";
	}

	private static String sanitize(String s) {
		StringBuilder sb = new StringBuilder();
		for (char c : s.toCharArray()) {
			boolean ok = Character.isLetterOrDigit(c) || c == '_' || c == '.' || c == '$' || c == '-';
			sb.append(ok ? c : '_');
			if (sb.length() >= 120) {
				break;
			}
		}
		return sb.length() == 0 ? "_class" : sb.toString();
	}
}
