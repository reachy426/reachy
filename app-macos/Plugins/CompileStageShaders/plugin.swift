import Foundation
import PackagePlugin

@main struct CompileStageShaders: BuildToolPlugin {
    func createBuildCommands(context: PluginContext, target: Target) throws -> [Command] {
        let source = context.package.directoryURL.appending(path: "Shaders/StageDisplay.metal")
        let library = context.pluginWorkDirectoryURL.appending(path: "default.metallib")
        return [.buildCommand(displayName: "Compile stage display shaders",
                              executable: URL(fileURLWithPath: "/usr/bin/xcrun"),
                              arguments: ["-sdk", "macosx", "metal", "-mmacosx-version-min=15.0",
                                          "-o", library.path, source.path],
                              inputFiles: [source], outputFiles: [library])]
    }
}
