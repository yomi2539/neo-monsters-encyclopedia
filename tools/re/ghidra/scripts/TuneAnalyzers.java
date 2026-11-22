/* Ghidra preScript: tune analyzers for huge IL2CPP binaries.
 * Disables the slowest analyzers that add little value when we restore
 * symbols ourselves from Il2CppDumper's script.json.
 */
import ghidra.app.script.GhidraScript;
import ghidra.program.model.listing.Program;

public class TuneAnalyzers extends GhidraScript {

	@Override
	public void run() throws Exception {
		var options = currentProgram.getOptions(Program.ANALYSIS_PROPERTIES);

		// We create all functions ourselves from Il2CppDumper's script.json,
		// so every whole-image scanner below only burns RAM/time for nothing.
		String[] disable = {
			"Decompiler Parameter ID",
			"Function Start Search",
			"Aggressive Instruction Finder",
			"Non-Returning Functions - Discovered",
			"Shared Return Calls",
			"GCC Exception Handlers",
			"Embedded Media",
		};
		for (String name : disable) {
			if (!options.contains(name)) {
				println("[TuneAnalyzers] WARNING: unknown analysis option '" + name +
						"' — check spelling against this Ghidra version");
				continue;
			}
			options.setBoolean(name, false);
		}
		options.setBoolean("ASCII Strings", true);

		println("[TuneAnalyzers] analysis options tuned for IL2CPP (heavy scanners off)");
	}
}
