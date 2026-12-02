package ao.kixicapital.kixi_app

import android.os.Bundle
import android.view.WindowManager
import io.flutter.embedding.android.FlutterActivity

class MainActivity : FlutterActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        // MASVS-PLATFORM: sem capturas nem gravações de ecrã, e a miniatura da app nos
        // recentes fica em branco. Vale para a app inteira e não só para alguns ecrãs:
        // quase todos mostram dados pessoais ou financeiros (salário e capacidade no
        // mercado, carteira, movimentos, perfil, validação, mandato, comprovativos), e
        // ligar e desligar por rota deixava janelas (diálogos, transições, a miniatura do
        // último ecrã) em que os dados ficavam expostos.
        window.setFlags(
            WindowManager.LayoutParams.FLAG_SECURE,
            WindowManager.LayoutParams.FLAG_SECURE,
        )
        super.onCreate(savedInstanceState)
    }
}
