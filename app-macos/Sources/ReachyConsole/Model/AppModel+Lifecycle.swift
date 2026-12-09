import Foundation

extension AppModel {
    func isCurrent(_ candidate: BridgeClient) -> Bool {
        client?.base == candidate.base && client?.token == candidate.token
    }

    func bootstrap() async {
        if let launchTask { await launchTask.value; return }
        guard !launchWithoutRobot, !Task.isCancelled, process == nil, shutdownTask == nil else { return }
        generation += 1
        let generation = self.generation
        resetBridgeSource()
        busy = true
        stage = "launching"
        let bridge = BridgeProcess()
        process = bridge
        let testRepo = BridgeProcess.testRepo
        let fake = demoMode || testRepo != nil
        let config = BridgeProcess.Config(python: pythonPath, repo: testRepo ?? repoPath,
                                          serial: serial, demo: fake, secrets: fake ? [:] : Keychain.all(),
                                          interactionStartup: interactionStartup)
        let launch = Task { [weak self] in
            guard let self, self.generation == generation, !Task.isCancelled else { return }
            defer {
                if self.generation == generation {
                    launchTask = nil
                    busy = false
                }
            }
            do {
                let (client, snapshot) = try await bridge.launch(config)
                guard self.generation == generation, !Task.isCancelled else { return }
                self.client = client
                _ = applySnapshot(snapshot, request: nextSnapshotRequest())
                startStream(client)
                startPolling(client)
                if !fake { startAudioMonitor(client) }
                await loadCatalogs()
            } catch {
                guard self.generation == generation, !Task.isCancelled else { return }
                let message = (error as? LocalizedError)?.errorDescription ?? "\(error)"
                await beginShutdown(failure: message).value
            }
        }
        launchTask = launch
        await launch.value
    }

    func shutdown() async {
        restartTask?.cancel()
        restartTask = nil
        await beginShutdown().value
    }

    func restartBridge() async {
        guard !launchWithoutRobot, !Task.isCancelled else { return }
        if let restartTask { await restartTask.value; return }
        let stopping = beginShutdown()
        let restart = Task { [weak self] in
            await stopping.value
            guard let self, !Task.isCancelled else { return }
            defer { if !Task.isCancelled { restartTask = nil } }
            await bootstrap()
        }
        restartTask = restart
        await restart.value
    }

    private func beginShutdown(failure: String? = nil) -> Task<Void, Never> {
        if let shutdownTask { return shutdownTask }
        generation += 1
        launchTask?.cancel()
        launchTask = nil
        audioTask?.cancel()
        audioTask = nil
        audioReportTask?.cancel()
        audioReportTask = nil
        audioMonitor.stop()
        pollTask?.cancel()
        pollTask = nil
        streamTask?.cancel()
        streamTask = nil
        client = nil
        resetBridgeSource()
        stageSpeechSuppressed = false
        audioAvailability = .init()
        audioIssue = nil
        stage = failure == nil ? "init" : "error"
        errorText = failure ?? ""
        busy = false

        // Keep ownership (including processRunning) until the child has actually exited.
        let bridge = process
        let stopping = Task { [weak self] in
            await bridge?.terminate()
            self?.process = nil
            self?.shutdownTask = nil
        }
        shutdownTask = stopping
        return stopping
    }

    private func startPolling(_ client: BridgeClient) {
        pollTask = Task { [weak self] in
            while !Task.isCancelled {
                try? await Task.sleep(for: .seconds(2))
                guard let self, isCurrent(client), !Task.isCancelled else { return }
                await refreshState()
            }
        }
    }
}
