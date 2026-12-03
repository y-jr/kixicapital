import java.io.FileInputStream
import java.util.Properties

plugins {
    id("com.android.application")
    // The Flutter Gradle Plugin must be applied after the Android and Kotlin Gradle plugins.
    id("dev.flutter.flutter-gradle-plugin")
}

// Assinatura do release (revisão de segurança pós-S6, B2). Vem de variáveis de ambiente ou,
// em alternativa, de android/key.properties (fora do git): storeFile, storePassword, keyAlias,
// keyPassword. Sem ela, o build de release falha. KIXI_ASSINATURA_DEBUG=1 (só a CI do MobSF)
// assina com a chave de debug, com aviso: esse APK nunca se publica.
val propriedadesChave = Properties().apply {
    val ficheiro = rootProject.file("key.properties")
    if (ficheiro.exists()) FileInputStream(ficheiro).use { load(it) }
}

fun valorAssinatura(variavel: String, propriedade: String): String? =
    System.getenv(variavel)?.takeIf { it.isNotBlank() }
        ?: propriedadesChave.getProperty(propriedade)?.takeIf { it.isNotBlank() }

val chaveFicheiro = valorAssinatura("KIXI_ANDROID_KEYSTORE", "storeFile")
val chaveSenha = valorAssinatura("KIXI_ANDROID_KEYSTORE_SENHA", "storePassword")
val chaveAlias = valorAssinatura("KIXI_ANDROID_CHAVE_ALIAS", "keyAlias")
val chaveAliasSenha = valorAssinatura("KIXI_ANDROID_CHAVE_SENHA", "keyPassword")
val temAssinaturaRelease =
    listOf(chaveFicheiro, chaveSenha, chaveAlias, chaveAliasSenha).all { it != null }
val assinaturaDebug = System.getenv("KIXI_ASSINATURA_DEBUG") == "1"

android {
    namespace = "ao.kixicapital.kixi_app"
    compileSdk = flutter.compileSdkVersion
    ndkVersion = flutter.ndkVersion

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    defaultConfig {
        // TODO: Specify your own unique Application ID (https://developer.android.com/studio/build/application-id.html).
        applicationId = "ao.kixicapital.kixi_app"
        // You can update the following values to match your application needs.
        // For more information, see: https://flutter.dev/to/review-gradle-config.
        // RNF-15: Android 8 (API 26) ou mais recente. O valor do Flutter (24) aceitava o Android 7.
        minSdk = 26
        targetSdk = flutter.targetSdkVersion
        // Uses the version code from pubspec.yaml. When using split APKs, 1000 * ABI_VERSION
        // is added automatically by Flutter. (https://developer.android.com/studio/build/configure-apk-splits#configure-APK-versions)
        // You can force using the value of versionCode by specifying the `-P force-version-code-ignoring-abi=true`
        // flag during build.
        versionCode = flutter.versionCode
        versionName = flutter.versionName
    }

    signingConfigs {
        if (temAssinaturaRelease) {
            create("release") {
                // Caminho absoluto ou relativo a android/.
                storeFile = rootProject.file(chaveFicheiro!!)
                storePassword = chaveSenha
                keyAlias = chaveAlias
                keyPassword = chaveAliasSenha
            }
        }
    }

    buildTypes {
        release {
            signingConfig = when {
                temAssinaturaRelease -> signingConfigs.getByName("release")
                assinaturaDebug -> signingConfigs.getByName("debug")
                else -> null
            }
        }
    }
}

kotlin {
    compilerOptions {
        jvmTarget = org.jetbrains.kotlin.gradle.dsl.JvmTarget.JVM_17
    }
}

flutter {
    source = "../.."
}

// Sem assinatura de release, qualquer tarefa de release (assemble, bundle, package) falha
// antes de começar, em vez de produzir um APK sem assinatura ou com a chave de debug.
gradle.taskGraph.whenReady {
    val pedeRelease = allTasks.any {
        it.project == project &&
            it.name.endsWith("Release") &&
            (it.name.startsWith("assemble") || it.name.startsWith("bundle") ||
                it.name.startsWith("package"))
    }
    if (!pedeRelease || temAssinaturaRelease) return@whenReady
    if (assinaturaDebug) {
        // No stderr: o `flutter build` (sem -v) esconde o log do Gradle, mas mostra o stderr.
        System.err.println(
            "AVISO: release assinado com a chave de DEBUG (KIXI_ASSINATURA_DEBUG=1). " +
                "Só para análise (MobSF); nunca publicar este APK.",
        )
        return@whenReady
    }
    throw GradleException(
        "Falta a assinatura de release: defina KIXI_ANDROID_KEYSTORE, " +
            "KIXI_ANDROID_KEYSTORE_SENHA, KIXI_ANDROID_CHAVE_ALIAS e KIXI_ANDROID_CHAVE_SENHA " +
            "(ou android/key.properties). Ver front/README.md.",
    )
}
