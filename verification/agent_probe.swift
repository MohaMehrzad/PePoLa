// Optional usability study only. The language tools have no dependency on Swift,
// Apple Intelligence, a model provider, or these research inputs.
import Foundation
import FoundationModels

struct Question: Decodable {
    let id: String
    let prompt: String
}

struct Observation: Encodable {
    let id: String
    let reply: String?
    let error: String?
}

@main
struct Probe {
    static func main() async throws {
        let model = SystemLanguageModel.default
        guard model.isAvailable else {
            FileHandle.standardError.write(Data("On-device language model unavailable\n".utf8))
            exit(2)
        }
        let questions = try JSONDecoder().decode([Question].self,
            from: FileHandle.standardInput.readDataToEndOfFile())
        let encoder = JSONEncoder()
        encoder.outputFormatting = [.sortedKeys, .withoutEscapingSlashes]
        let settings = GenerationOptions(samplingMode: .greedy, maximumResponseTokens: 64)
        for question in questions {
            let result: Observation
            do {
                let session = LanguageModelSession(model: model, tools: [])
                let answer = try await session.respond(to: question.prompt, options: settings)
                result = Observation(id: question.id, reply: answer.content, error: nil)
            } catch {
                result = Observation(id: question.id, reply: nil,
                                     error: String(describing: type(of: error)))
            }
            var line = try encoder.encode(result)
            line.append(10)
            try FileHandle.standardOutput.write(contentsOf: line)
        }
    }
}
