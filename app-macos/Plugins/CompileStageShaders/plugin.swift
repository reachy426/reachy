import Foundation
import PackagePlugin

@main struct CompileStageShaders: BuildToolPlugin {
    func createBuildCommands(context: PluginContext, target: Target) throws -> [Command] {
        let shaders = context.package.directoryURL.appending(path: "Shaders")
        let source = shaders.appending(path: "StageDisplay.metal")
        let headers = ["StageLenses.h", "StageMaterials.h"].map { shaders.appending(path: $0) }
        let library = context.pluginWorkDirectoryURL.appending(path: "default.metallib")
        return [.buildCommand(displayName: "Compile stage display shaders",
                              executable: URL(fileURLWithPath: "/usr/bin/xcrun"),
                              arguments: ["-sdk", "macosx", "metal", "-mmacosx-version-min=15.0",
                                          "-o", library.path, source.path],
                              inputFiles: [source] + headers, outputFiles: [library])]
    }
}
