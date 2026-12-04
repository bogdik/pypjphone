import pjsua2 as pj
import application


class AudioMediaPlayer(pj.AudioMediaPlayer):
    instance = None
    def __init__(self,app):
        pj.AudioMediaPlayer.__init__(self)
        pj.AudioMediaPlayer.instance = self
        self.app = app

    def onEof2(self):
        print("endOf Play")

if __name__ == '__main__':
    application.main()
