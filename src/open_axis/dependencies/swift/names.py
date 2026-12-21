"""Names the Swift reader treats specially: keywords, and the modules of the toolchain and SDKs."""

from __future__ import annotations

# Keywords and contextual keywords that never name a declaration of the module.
KEYWORDS = frozenset(
    """Any Protocol Self Type _ any as async await borrowing break case catch consuming continue
    convenience default defer deinit didSet do dynamic each else fallthrough false fileprivate
    final for get guard if import in indirect infix init inout internal is isolated lazy mutating
    nil nonisolated nonmutating open operator optional override package postfix precedencegroup
    prefix private public repeat required rethrows return self set some static subscript super
    switch throw throws true try unowned weak where while willSet""".split()  # noqa: SIM905
)

# Modules of the Swift toolchain and Apple's SDKs: importing one is not an external dependency.
SYSTEM_MODULES = frozenset(
    """Accelerate Accessibility ActivityKit AppIntents AppKit ARKit AudioToolbox
    AuthenticationServices AVFoundation AVKit BackgroundTasks CallKit CarPlay Charts CloudKit
    Cocoa CompilerPluginSupport Combine Contacts ContactsUI CoreAudio CoreBluetooth CoreData
    CoreFoundation CoreGraphics CoreHaptics CoreImage CoreLocation CoreML CoreMedia CoreMotion
    CoreNFC CoreServices CoreSpotlight CoreTelephony CoreText CoreTransferable CoreVideo
    CryptoKit Darwin DeveloperToolsSupport DeviceCheck Dispatch Distributed EventKit EventKitUI
    ExtensionKit FamilyControls Foundation FoundationEssentials FoundationNetworking
    GameController GameKit Glibc HealthKit HomeKit ImageIO Intents IntentsUI JavaScriptCore
    LinkPresentation LocalAuthentication MapKit MediaPlayer MessageUI Metal MetalKit
    MultipeerConnectivity NaturalLanguage Network NotificationCenter ObjectiveC Observation OSLog
    PackageDescription PackagePlugin PassKit PDFKit Photos PhotosUI QuartzCore QuickLook
    RealityKit RegexBuilder SafariServices SceneKit Security Speech SpriteKit StoreKit Swift
    SwiftData SwiftUI Synchronization SystemConfiguration Testing TipKit UIKit
    UniformTypeIdentifiers UserNotifications Vision VisionKit WatchKit WebKit WidgetKit XCTest
    os""".split()  # noqa: SIM905
)
