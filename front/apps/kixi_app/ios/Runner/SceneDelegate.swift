import Flutter
import UIKit

/// MASVS-PLATFORM: ao sair de ativa (app switcher, centro de controlo, chamada), a janela
/// fica coberta pelo ecrã de arranque, para a miniatura do app switcher não mostrar dados
/// pessoais ou financeiros. A cobertura sai quando a cena volta a estar ativa.
///
/// Usa as notificações da cena e não os métodos do `UISceneDelegate`: o
/// `FlutterSceneDelegate` implementa-os para passar o ciclo de vida ao Flutter, mas não os
/// declara no cabeçalho, por isso não se podem reescrever chamando o `super`.
class SceneDelegate: FlutterSceneDelegate {
  private var cobertura: UIView?
  private var observadores: [NSObjectProtocol] = []

  override init() {
    super.init()
    let centro = NotificationCenter.default
    observadores = [
      centro.addObserver(
        forName: UIScene.willDeactivateNotification, object: nil, queue: .main
      ) { [weak self] aviso in
        self?.cobrir(aviso.object as? UIScene)
      },
      centro.addObserver(
        forName: UIScene.didActivateNotification, object: nil, queue: .main
      ) { [weak self] aviso in
        self?.descobrir(aviso.object as? UIScene)
      },
    ]
  }

  deinit {
    observadores.forEach { NotificationCenter.default.removeObserver($0) }
  }

  private func eDestaCena(_ cena: UIScene?) -> UIWindow? {
    guard let janela = window else { return nil }
    if let cena = cena, janela.windowScene !== cena { return nil }
    return janela
  }

  private func cobrir(_ cena: UIScene?) {
    guard cobertura == nil, let janela = eDestaCena(cena) else { return }
    let vista =
      UIStoryboard(name: "LaunchScreen", bundle: nil)
      .instantiateInitialViewController()?.view ?? UIView()
    if vista.backgroundColor == nil { vista.backgroundColor = .systemBackground }
    vista.frame = janela.bounds
    vista.autoresizingMask = [.flexibleWidth, .flexibleHeight]
    vista.accessibilityElementsHidden = true
    janela.addSubview(vista)
    cobertura = vista
  }

  private func descobrir(_ cena: UIScene?) {
    guard eDestaCena(cena) != nil else { return }
    cobertura?.removeFromSuperview()
    cobertura = nil
  }
}
