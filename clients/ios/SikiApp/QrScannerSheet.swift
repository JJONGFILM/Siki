import AVFoundation
import SikiCore
import SwiftUI

struct QrScannerSheet: View {
    let onPaired: (SikiPairingPayload) -> Void
    @Environment(\.dismiss) private var dismiss

    @State private var manualUri: String = ""
    @State private var errorText: String?

    var body: some View {
        NavigationStack {
            VStack(spacing: 16) {
                Text("맥 Siki 앱에 뜬 QR 코드를 비추면 서버 주소와 보안 키가 자동으로 연결돼요.")
                    .font(.system(size: 13))
                    .foregroundStyle(SikiColor.inkSecondary)
                    .frame(maxWidth: .infinity, alignment: .leading)

                ZStack {
                    QrCameraRepresentable { code in
                        if let parsed = SikiPairingPayload.parse(code) {
                            onPaired(parsed)
                            dismiss()
                        } else {
                            errorText = "Siki 페어링 QR 코드가 아니에요."
                        }
                    }
                    .clipShape(RoundedRectangle(cornerRadius: 16, style: .continuous))

                    RoundedRectangle(cornerRadius: 18, style: .continuous)
                        .stroke(Color.white.opacity(0.88), lineWidth: 2)
                        .frame(width: 176, height: 176)
                }
                .frame(height: 260)

                VStack(alignment: .leading, spacing: 8) {
                    Text("또는 PC에서 복사한 페어링 링크 붙여넣기")
                        .font(.system(size: 12, weight: .medium))
                        .foregroundStyle(SikiColor.inkMuted)
                    TextField("siki://pair?v=1&server=...", text: $manualUri)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                        .padding(11)
                        .background(SikiColor.surface)
                        .overlay(RoundedRectangle(cornerRadius: 10).stroke(SikiColor.border, lineWidth: 1))
                        .clipShape(RoundedRectangle(cornerRadius: 10))
                        .font(.system(size: 13, design: .monospaced))

                    if let err = errorText {
                        Text(err)
                            .font(.system(size: 12))
                            .foregroundStyle(SikiColor.accent)
                    }

                    Button {
                        if let parsed = SikiPairingPayload.parse(manualUri) {
                            onPaired(parsed)
                            dismiss()
                        } else {
                            errorText = "올바른 siki://pair 링크 또는 서버 주소를 입력해 주세요."
                        }
                    } label: {
                        Text("링크로 바로 연결")
                            .font(.system(size: 13.5, weight: .semibold))
                            .foregroundStyle(Color.white)
                            .frame(maxWidth: .infinity)
                            .padding(.vertical, 12)
                            .background(manualUri.isEmpty ? SikiColor.borderStrong : SikiColor.accent)
                            .clipShape(RoundedRectangle(cornerRadius: 12, style: .continuous))
                    }
                    .disabled(manualUri.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                }

                Spacer()
            }
            .padding(20)
            .background(SikiColor.canvas.ignoresSafeArea())
            .navigationTitle("PC 앱 QR 연결")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) {
                    Button("닫기") { dismiss() }
                        .foregroundStyle(SikiColor.inkSecondary)
                }
            }
        }
    }
}

private struct QrCameraRepresentable: UIViewControllerRepresentable {
    let onDetected: (String) -> Void

    func makeUIViewController(context: Context) -> QrScannerViewController {
        let vc = QrScannerViewController()
        vc.onDetected = onDetected
        return vc
    }

    func updateUIViewController(_ uiViewController: QrScannerViewController, context: Context) {}
}

private final class QrScannerViewController: UIViewController, AVCaptureMetadataOutputObjectsDelegate {
    var onDetected: ((String) -> Void)?
    private let session = AVCaptureSession()
    private var previewLayer: AVCaptureVideoPreviewLayer?
    private var didEmit = false

    override func viewDidLoad() {
        super.viewDidLoad()
        view.backgroundColor = UIColor(SikiColor.ink)
        configureCamera()
    }

    override func viewDidLayoutSubviews() {
        super.viewDidLayoutSubviews()
        previewLayer?.frame = view.bounds
    }

    override func viewWillDisappear(_ animated: Bool) {
        super.viewWillDisappear(animated)
        if session.isRunning { session.stopRunning() }
    }

    private func configureCamera() {
        guard let device = AVCaptureDevice.default(for: .video),
              let input = try? AVCaptureDeviceInput(device: device),
              session.canAddInput(input) else {
            return
        }
        session.addInput(input)
        let output = AVCaptureMetadataOutput()
        guard session.canAddOutput(output) else { return }
        session.addOutput(output)
        output.setMetadataObjectsDelegate(self, queue: .main)
        output.metadataObjectTypes = [.qr]

        let preview = AVCaptureVideoPreviewLayer(session: session)
        preview.videoGravity = .resizeAspectFill
        preview.frame = view.bounds
        view.layer.addSublayer(preview)
        previewLayer = preview

        DispatchQueue.global(qos: .userInitiated).async { [weak self] in
            self?.session.startRunning()
        }
    }

    func metadataOutput(
        _ output: AVCaptureMetadataOutput,
        didOutput metadataObjects: [AVMetadataObject],
        from connection: AVCaptureConnection
    ) {
        guard !didEmit,
              let obj = metadataObjects.first as? AVMetadataMachineReadableCodeObject,
              let value = obj.stringValue, !value.isEmpty else {
            return
        }
        didEmit = true
        session.stopRunning()
        onDetected?(value)
    }
}
