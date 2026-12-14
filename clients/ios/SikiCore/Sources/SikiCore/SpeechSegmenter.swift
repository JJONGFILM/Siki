import Foundation

public struct SikiSpeechChunk: Sendable {
    public let pcm16: [Int16]
    public let sampleRate: Int
    public let durationSeconds: Double
    public let startedAt: Date
    public let endedAt: Date

    public func encodeWav() -> Data {
        WavEncoder.encodeMono16Bit(samples: pcm16, sampleRate: sampleRate)
    }
}

public enum WavEncoder {
    public static func encodeMono16Bit(samples: [Int16], sampleRate: Int = 16000) -> Data {
        let dataBytes = samples.count * 2
        let riffSize = UInt32(36 + dataBytes)
        let byteRate = UInt32(sampleRate * 2)

        var data = Data(capacity: 44 + dataBytes)
        data.append("RIFF".data(using: .ascii)!)
        appendLE(&data, riffSize)
        data.append("WAVE".data(using: .ascii)!)
        data.append("fmt ".data(using: .ascii)!)
        appendLE(&data, UInt32(16))           // PCM subchunk size
        appendLE(&data, UInt16(1))            // PCM format
        appendLE(&data, UInt16(1))            // Mono
        appendLE(&data, UInt32(sampleRate))
        appendLE(&data, byteRate)
        appendLE(&data, UInt16(2))            // Block align
        appendLE(&data, UInt16(16))           // Bits per sample
        data.append("data".data(using: .ascii)!)
        appendLE(&data, UInt32(dataBytes))
        samples.withUnsafeBufferPointer { ptr in
            if let base = ptr.baseAddress {
                data.append(UnsafeBufferPointer(start: base, count: ptr.count))
            }
        }
        return data
    }

    private static func appendLE<T: FixedWidthInteger>(_ data: inout Data, _ value: T) {
        var le = value.littleEndian
        withUnsafeBytes(of: &le) { data.append(contentsOf: $0) }
    }
}

/// Pure-Swift 16kHz PCM adaptive voice activity segmenter (mirrors Android Silero/hangover cadence).
public final class SpeechSegmenter {
    public let sampleRate: Int
    public var threshold: Float
    public let maxSegmentSeconds: Double
    public let minSegmentSeconds: Double
    public let hangoverSeconds: Double

    private var noiseFloor: Float = 0.008
    private var preRoll: [Int16] = []
    private let preRollMaxSamples: Int
    private var activeSamples: [Int16] = []
    private var inSpeech: Bool = false
    private var speechStartedAt: Date = Date()
    private var silentSamplesSinceSpeech: Int = 0

    public init(
        sampleRate: Int = 16000,
        threshold: Float = 0.35,
        minSegmentSeconds: Double = 0.7,
        maxSegmentSeconds: Double = 20.0,
        hangoverSeconds: Double = 1.1
    ) {
        self.sampleRate = sampleRate
        self.threshold = threshold
        self.minSegmentSeconds = minSegmentSeconds
        self.maxSegmentSeconds = maxSegmentSeconds
        self.hangoverSeconds = hangoverSeconds
        self.preRollMaxSamples = Int(Double(sampleRate) * 0.45)
    }

    public func reset() {
        preRoll.removeAll(keepingCapacity: true)
        activeSamples.removeAll(keepingCapacity: true)
        inSpeech = false
        silentSamplesSinceSpeech = 0
    }

    /// Processes a 16kHz mono float buffer (`[-1, 1]`), returning normalized speech activity [0..1] and any completed chunk.
    public func process(floatSamples: [Float], timestamp: Date = Date()) -> (probability: Float, isSpeaking: Bool, completed: SikiSpeechChunk?) {
        guard !floatSamples.isEmpty else { return (0, inSpeech, nil) }

        var sumSq: Float = 0
        var pcm16 = [Int16]()
        pcm16.reserveCapacity(floatSamples.count)
        for s in floatSamples {
            let clamped = max(-1.0, min(1.0, s))
            sumSq += clamped * clamped
            pcm16.append(Int16(clamped * 32767.0))
        }
        let rms = sqrt(sumSq / Float(floatSamples.count))

        // Map adaptive SNR over noise floor into a smooth [0, 1] speech score
        if !inSpeech {
            noiseFloor = max(0.003, min(0.06, noiseFloor * 0.97 + rms * 0.03))
        }
        let gateRms = max(0.012, noiseFloor * 2.2) * (0.45 + threshold * 1.4)
        let prob = min(1.0, max(0.0, (rms / max(gateRms, 0.001)) * 0.52))
        let voiced = prob >= threshold

        var completed: SikiSpeechChunk?

        if voiced {
            if !inSpeech {
                inSpeech = true
                speechStartedAt = timestamp
                activeSamples = preRoll
                preRoll.removeAll(keepingCapacity: true)
            }
            silentSamplesSinceSpeech = 0
            activeSamples.append(contentsOf: pcm16)
        } else if inSpeech {
            activeSamples.append(contentsOf: pcm16)
            silentSamplesSinceSpeech += pcm16.count
            let hangoverSamples = Int(hangoverSeconds * Double(sampleRate))
            if silentSamplesSinceSpeech >= hangoverSamples {
                completed = finalizeCurrentChunk(endedAt: timestamp)
            }
        } else {
            preRoll.append(contentsOf: pcm16)
            if preRoll.count > preRollMaxSamples {
                preRoll.removeFirst(preRoll.count - preRollMaxSamples)
            }
        }

        if inSpeech && Double(activeSamples.count) / Double(sampleRate) >= maxSegmentSeconds {
            completed = finalizeCurrentChunk(endedAt: timestamp)
        }

        return (prob, inSpeech, completed)
    }

    public func flush(endedAt: Date = Date()) -> SikiSpeechChunk? {
        guard inSpeech else { return nil }
        return finalizeCurrentChunk(endedAt: endedAt)
    }

    private func finalizeCurrentChunk(endedAt: Date) -> SikiSpeechChunk? {
        let samples = activeSamples
        let started = speechStartedAt
        activeSamples.removeAll(keepingCapacity: true)
        inSpeech = false
        silentSamplesSinceSpeech = 0

        let duration = Double(samples.count) / Double(sampleRate)
        guard duration >= minSegmentSeconds else { return nil }
        return SikiSpeechChunk(
            pcm16: samples,
            sampleRate: sampleRate,
            durationSeconds: duration,
            startedAt: started,
            endedAt: endedAt
        )
    }
}
