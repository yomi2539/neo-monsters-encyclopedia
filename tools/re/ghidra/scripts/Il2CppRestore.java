/* Ghidra postScript: restore IL2CPP symbols into the imported libil2cpp.so.
 *
 * Ported to Java from Il2CppDumper's Jython ghidra.py / ghidra_with_struct.py
 * (Ghidra 12 removed Jython). Runs fully headless — no askFile().
 *
 * Usage (analyzeHeadless -postScript):
 *   Il2CppRestore.java <script.json> [--sig]
 *
 *   <script.json>  path to Il2CppDumper output script.json
 *   --sig          optional: also apply C signatures from script.json
 *                  (only useful after il2cpp.h types are imported; failures are counted, never fatal)
 *
 * What it does:
 *   1. Creates functions at every address in "Addresses"
 *   2. Renames functions from "ScriptMethod"        -> e.g. Foo.Bar$$Baz
 *   3. Labels string literals from "ScriptString"   -> StringLiteral_N + EOL comment with content
 *   4. Names metadata objects from "ScriptMetadata" + "ScriptMetadataMethod"
 */
import java.io.FileReader;
import java.util.ArrayList;
import java.util.List;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;

import ghidra.app.script.GhidraScript;
import ghidra.app.cmd.function.ApplyFunctionSignatureCmd;
import ghidra.app.util.cparser.C.CParserUtils;
import ghidra.program.model.address.Address;
import ghidra.program.model.listing.Function;
import ghidra.program.model.symbol.SourceType;

public class Il2CppRestore extends GhidraScript {

	private long created = 0, renamedMethods = 0, strings = 0, renamedMeta = 0,
			renamedMetaMethods = 0, sigOk = 0, sigFail = 0;

	@Override
	public void run() throws Exception {
		String[] args = getScriptArgs();
		if (args.length < 1) {
			printerr("Usage: Il2CppRestore.java <script.json> [--sig]");
			return;
		}
		String jsonPath = args[0];
		boolean applySig = false;
		for (int i = 1; i < args.length; i++) {
			if ("--sig".equals(args[i])) {
				applySig = true;
			}
		}

		println("[Il2CppRestore] parsing " + jsonPath);
		JsonObject data;
		try (FileReader reader = new FileReader(jsonPath)) {
			data = JsonParser.parseReader(reader).getAsJsonObject();
		}

		Address base = currentProgram.getImageBase();
		println("[Il2CppRestore] image base = " + base);

		int txId = currentProgram.startTransaction("Il2CppRestore");
		boolean commit = true;
		try {
			JsonArray addresses = optArr(data, "Addresses");
			if (addresses != null) {
				monitor.initialize(addresses.size());
				monitor.setMessage("Il2Cpp: creating functions");
				int n = addresses.size() - 1; // original script skips last entry
				for (int i = 0; i < n; i++) {
					Address a = base.add(addresses.get(i).getAsLong());
					if (getFunctionAt(a) == null && currentProgram.getMemory().contains(a)) {
						if (createFunction(a, null) != null) {
							created++;
						}
					}
					if ((i & 0x3FFF) == 0) {
						monitor.checkCanceled();
					}
					monitor.incrementProgress(1);
				}
				println("[Il2CppRestore] functions created: " + created);
			}

			JsonArray methods = optArr(data, "ScriptMethod");
			List<String[]> sigs = new ArrayList<>();
			if (methods != null) {
				monitor.initialize(methods.size());
				monitor.setMessage("Il2Cpp: renaming methods");
				for (JsonElement el : methods) {
					JsonObject m = el.getAsJsonObject();
					Address a = base.add(m.get("Address").getAsLong());
					String name = clean(m.get("Name").getAsString());
					createLabel(a, name, true, SourceType.USER_DEFINED);
					Function f = getFunctionAt(a);
					if (f != null && !name.equals(f.getName())) {
						f.setName(name, SourceType.USER_DEFINED);
					}
					renamedMethods++;
					sigs.add(new String[] { m.get("Signature").getAsString(), name,
							Long.toString(m.get("Address").getAsLong()) });
					if ((renamedMethods & 0x3FFF) == 0) {
						monitor.checkCanceled();
					}
					monitor.incrementProgress(1);
				}
				println("[Il2CppRestore] methods renamed: " + renamedMethods);
			}

			JsonArray strs = optArr(data, "ScriptString");
			if (strs != null) {
				monitor.initialize(strs.size());
				monitor.setMessage("Il2Cpp: labeling string literals");
				int idx = 1;
				for (JsonElement el : strs) {
					JsonObject s = el.getAsJsonObject();
					Address a = base.add(s.get("Address").getAsLong());
					String value = s.get("Value").getAsString();
					createLabel(a, "StringLiteral_" + idx++, true, SourceType.USER_DEFINED);
					setEOLComment(a, value.length() > 200 ? value.substring(0, 200) : value);
					strings++;
					monitor.incrementProgress(1);
				}
				println("[Il2CppRestore] string literals labeled: " + strings);
			}

			JsonArray metas = optArr(data, "ScriptMetadata");
			if (metas != null) {
				monitor.initialize(metas.size());
				monitor.setMessage("Il2Cpp: naming metadata");
				for (JsonElement el : metas) {
					JsonObject m = el.getAsJsonObject();
					Address a = base.add(m.get("Address").getAsLong());
					String name = clean(m.get("Name").getAsString());
					createLabel(a, name, true, SourceType.USER_DEFINED);
					setEOLComment(a, name);
					renamedMeta++;
					monitor.incrementProgress(1);
				}
				println("[Il2CppRestore] metadata named: " + renamedMeta);
			}

			JsonArray metaMethods = optArr(data, "ScriptMetadataMethod");
			if (metaMethods != null) {
				monitor.initialize(metaMethods.size());
				monitor.setMessage("Il2Cpp: naming metadata methods");
				for (JsonElement el : metaMethods) {
					JsonObject m = el.getAsJsonObject();
					Address a = base.add(m.get("Address").getAsLong());
					String name = clean(m.get("Name").getAsString());
					createLabel(a, name, true, SourceType.USER_DEFINED);
					setEOLComment(a, name);
					renamedMetaMethods++;
					monitor.incrementProgress(1);
				}
				println("[Il2CppRestore] metadata methods named: " + renamedMetaMethods);
			}

			if (applySig) {
				monitor.initialize(sigs.size());
				monitor.setMessage("Il2Cpp: applying signatures");
				var dtmService = state.getTool().getService(ghidra.app.services.DataTypeManagerService.class);
				for (String[] e : sigs) {
					String sig = e[0];
					if (sig == null || sig.isEmpty()) {
						continue;
					}
					try {
						var fdef = CParserUtils.parseSignature(dtmService, currentProgram, sig, false);
						if (fdef != null) {
							fdef.setName(e[1]);
							Address a = base.add(Long.parseLong(e[2]));
							new ApplyFunctionSignatureCmd(a, fdef, SourceType.USER_DEFINED)
									.applyTo(currentProgram, monitor);
							sigOk++;
						}
						else {
							sigFail++;
						}
					}
					catch (Exception ex) {
						sigFail++;
					}
					monitor.incrementProgress(1);
				}
				println("[Il2CppRestore] signatures applied ok=" + sigOk + " fail=" + sigFail);
			}
		}
		catch (Exception ex) {
			commit = false;
			throw ex;
		}
		finally {
			currentProgram.endTransaction(txId, commit);
		}

		println("[Il2CppRestore] DONE. funcs=" + created + " methods=" + renamedMethods +
				" strings=" + strings + " meta=" + renamedMeta + " metaMethods=" + renamedMetaMethods +
				" sigOk=" + sigOk + " sigFail=" + sigFail);
	}

	private JsonArray optArr(JsonObject o, String key) {
		return o.has(key) && o.get(key).isJsonArray() ? o.getAsJsonArray(key) : null;
	}

	/** Ghidra-safe symbol name. */
	private static String clean(String name) {
		StringBuilder sb = new StringBuilder(Math.min(name.length(), 200));
		for (char c : name.toCharArray()) {
			switch (c) {
				case ' ':
				case '/':
				case '\\':
				case ':':
				case '%':
				case '|':
				case '"':
				case '\'':
				case ';':
				case '@':
					sb.append('_');
					break;
				default:
					sb.append(c);
			}
			if (sb.length() >= 190) {
				break;
			}
		}
		return sb.length() == 0 ? "sub_unknown" : sb.toString();
	}
}
