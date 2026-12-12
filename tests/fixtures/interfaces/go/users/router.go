package users

import "github.com/gin-gonic/gin"

func Register(r *gin.Engine) {
	v1 := r.Group("/v1")
	v1.GET("/users/:id", get)
	v1.POST("/users", create)
}
